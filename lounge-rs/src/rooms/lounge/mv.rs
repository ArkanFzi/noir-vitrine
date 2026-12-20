// GStreamer MV decoder: H.264/MP4 -> NV12 appsink -> wgpu YUV shader.
// Intel VAAPI by default; automatic fallback to software avdec_h264.
use crate::UserEvent;
use anyhow::{anyhow, Result};
use gstreamer as gst;
use gstreamer::prelude::*;
use gstreamer_app::AppSinkCallbacks;
use std::sync::mpsc::{self, Receiver, Sender, TryRecvError};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

#[derive(Clone, Debug)]
pub struct VideoFrame {
    pub width: usize,
    pub height: usize,
    pub y: Vec<u8>,
    pub uv: Vec<u8>,
}

#[derive(Clone, Debug, Default)]
pub struct MvStatus {
    pub active: bool,
    pub failed: bool,
    pub position_ms: f64,
}

enum MvCmd {
    Start { url: String, start_ms: f64, loop_: bool },
    Stop,
    StopAck(std::sync::mpsc::SyncSender<()>),
    Seek { ms: f64 },
}

pub struct MvPlayer {
    tx: Sender<MvCmd>,
    pub latest: Arc<Mutex<Option<VideoFrame>>>,
    pub status: Arc<Mutex<MvStatus>>,
}

impl MvPlayer {
    pub fn new(
        gpu: &str,
        proxy: winit::event_loop::EventLoopProxy<UserEvent>,
    ) -> Self {
        let (tx, rx) = mpsc::channel::<MvCmd>();
        let latest = Arc::new(Mutex::new(None::<VideoFrame>));
        let status = Arc::new(Mutex::new(MvStatus::default()));
        let latest_bg = latest.clone();
        let status_bg = status.clone();
        let prefer_nv = gpu.eq_ignore_ascii_case("nvidia");
        std::thread::Builder::new()
            .name("mv-gst".into())
            .spawn(move || {
                if let Err(e) = gst::init() {
                    log::error!("gst init gagal: {e}");
                    return;
                }
                gst_thread(rx, latest_bg, status_bg, proxy, prefer_nv);
            })
            .ok();
        Self { tx, latest, status }
    }

    pub fn start(&self, url: &str, start_ms: f64, loop_: bool) {
        let _ = self.tx.send(MvCmd::Start {
            url: url.to_string(),
            start_ms,
            loop_,
        });
    }

    pub fn stop(&self) {
        let _ = self.tx.send(MvCmd::Stop);
    }

    pub fn stop_blocking(&self) {
        let (ack_tx, ack_rx) = std::sync::mpsc::sync_channel::<()>(1);
        if self.tx.send(MvCmd::StopAck(ack_tx)).is_ok() {
            let _ = ack_rx.recv_timeout(std::time::Duration::from_millis(1500));
        }
    }

    pub fn seek(&self, ms: f64) {
        let _ = self.tx.send(MvCmd::Seek { ms });
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    Preroll,
    Seeking,
    Playing,
}

struct Active {
    pipeline: gst::Pipeline,
    url: String,
    start_ms: f64,
    loop_: bool,
    hardware: bool,
    phase: Phase,
    prerolled: bool,
    seek_done: bool,
}

fn make_pipeline(
    url: &str,
    hardware: bool,
    latest: Arc<Mutex<Option<VideoFrame>>>,
    proxy: winit::event_loop::EventLoopProxy<UserEvent>,
    generation: Arc<AtomicU64>,
    my_gen: u64,
) -> Result<gst::Pipeline> {
    let pipeline = gst::Pipeline::new();
    let range_src = crate::rooms::lounge::rangesrc::RangeSrc::new(url);
    let src = range_src
        .upcast::<gst::Element>();
    let demux = gst::ElementFactory::make("qtdemux")
        .build()
        .map_err(|e| anyhow!("qtdemux: {e}"))?;
    let queue = gst::ElementFactory::make("queue").build()?;
    let h264parse = gst::ElementFactory::make("h264parse").build()?;
    let decoder_name = if hardware { "vah264dec" } else { "avdec_h264" };
    let decoder = gst::ElementFactory::make(decoder_name)
        .build()
        .map_err(|e| anyhow!("{decoder_name}: {e}"))?;
    let post = if hardware {
        Some(gst::ElementFactory::make("vapostproc").build()?)
    } else {
        None
    };
    // vapostproc on this driver crashes when negotiating NV12 directly; I420
    // download works and videoconvertscale converts I420 -> NV12 cheaply.
    let i420_caps = gst::Caps::builder("video/x-raw")
        .field("format", "I420")
        .build();
    let i420_filter = if hardware {
        Some(
            gst::ElementFactory::make("capsfilter")
                .property("caps", &i420_caps)
                .build()?,
        )
    } else {
        None
    };
    let convert = gst::ElementFactory::make("videoconvertscale").build()?;
    let caps = gst::Caps::builder("video/x-raw")
        .field("format", "NV12")
        .build();
    let capsfilter = gst::ElementFactory::make("capsfilter")
        .property("caps", &caps)
        .build()?;
    let sink = gst::ElementFactory::make("appsink")
        .name("sink")
        .property("max-buffers", 2u32)
        .property("drop", true)
        .property("sync", true)
        .build()?;
    let app_sink = sink
        .clone()
        .downcast::<gstreamer_app::AppSink>()
        .map_err(|_| anyhow!("appsink downcast"))?;

    let callbacks = AppSinkCallbacks::builder()
        .new_sample(move |sink| {
            let sample = sink.pull_sample().map_err(|_| gst::FlowError::Eos)?;
            // Abaikan frame dari pipeline lama yang sedang di-teardown async.
            if generation.load(Ordering::SeqCst) != my_gen {
                return Ok(gst::FlowSuccess::Ok);
            }
            let caps = sample.caps().ok_or(gst::FlowError::Error)?;
            let info = gstreamer_video::VideoInfo::from_caps(&caps)
                .map_err(|_| gst::FlowError::Error)?;
            let buffer = sample.buffer().ok_or(gst::FlowError::Error)?;
            let map = buffer.map_readable().map_err(|_| gst::FlowError::Error)?;
            let width = info.width() as usize;
            let height = info.height() as usize;
            if width == 0 || height == 0 || height % 2 != 0 {
                return Ok(gst::FlowSuccess::Ok);
            }
            let strides = info.stride();
            let stride_y = strides.first().copied().unwrap_or(width as i32).max(1) as usize;
            let stride_uv = strides.get(1).copied().unwrap_or((width as i32).max(1)) as usize;
            let data = map.as_slice();
            let y_size = width * height;
            let uv_size = width * (height / 2);
            let uv_offset = stride_y * height;
            if data.len() < uv_offset + stride_uv * (height / 2) {
                return Ok(gst::FlowSuccess::Ok);
            }
            let mut y = vec![0u8; y_size];
            for row in 0..height {
                let s = row * stride_y;
                y[row * width..(row + 1) * width].copy_from_slice(&data[s..s + width]);
            }
            let mut uv = vec![0u8; uv_size];
            for row in 0..(height / 2) {
                let s = uv_offset + row * stride_uv;
                uv[row * width..(row + 1) * width].copy_from_slice(&data[s..s + width]);
            }
            if let Ok(mut slot) = latest.lock() {
                *slot = Some(VideoFrame { width, height, y, uv });
            }
            let _ = proxy.send_event(UserEvent::Frame);
            Ok(gst::FlowSuccess::Ok)
        })
        .build();
    app_sink.set_callbacks(callbacks);

    pipeline.add_many(&[
        &src, &demux, &queue, &h264parse, &decoder,
    ])
    .map_err(|e| anyhow!("add_many: {e}"))?;
    if let Some(p) = &post {
        pipeline.add(p).map_err(|e| anyhow!("add post: {e}"))?;
    }
    if let Some(f) = &i420_filter {
        pipeline.add(f).map_err(|e| anyhow!("add i420 filter: {e}"))?;
    }
    pipeline
        .add_many(&[&convert, &capsfilter, &sink])
        .map_err(|e| anyhow!("add_many2: {e}"))?;

    // Dynamic pad from qtdemux: link video pad to queue.
    let queue_sink = queue
        .static_pad("sink")
        .ok_or_else(|| anyhow!("queue sink pad"))?;
    demux.connect_pad_added(move |_demux, src_pad| {
        let caps = src_pad
            .current_caps()
            .or_else(|| Some(src_pad.query_caps(None)));
        let is_video = caps
            .as_ref()
            .map(|c| c.structure(0).map(|s| s.name().starts_with("video/")).unwrap_or(false))
            .unwrap_or(false);
        if is_video {
            let _ = src_pad.link(&queue_sink);
        }
    });

    let chain: Vec<&gst::Element> = {
        let mut v: Vec<&gst::Element> = vec![&queue, &h264parse, &decoder];
        if let Some(p) = &post {
            v.push(p);
        }
        if let Some(f) = &i420_filter {
            v.push(f);
        }
        v.push(&convert);
        v.push(&capsfilter);
        v.push(&sink);
        v
    };
    for pair in chain.windows(2) {
        pair[0]
            .link(pair[1])
            .map_err(|e| anyhow!("link: {e}"))?;
    }
    // src ! demux
    src.link(&demux).map_err(|e| anyhow!("link src-demux: {e}"))?;
    Ok(pipeline)
}

#[allow(clippy::too_many_arguments)]
fn start_pipeline(
    url: &str,
    start_ms: f64,
    loop_: bool,
    hardware: bool,
    latest: &Arc<Mutex<Option<VideoFrame>>>,
    proxy: &winit::event_loop::EventLoopProxy<UserEvent>,
    generation: &Arc<AtomicU64>,
    my_gen: u64,
) -> Result<Active> {
    let pipeline = make_pipeline(url, hardware, latest.clone(), proxy.clone(), generation.clone(), my_gen)?;
    // Start in PAUSED so the pipeline can preroll; the initial seek is issued
    // only after preroll (a seek during async startup is rejected by GStreamer).
    let ret = pipeline.set_state(gst::State::Paused);
    if ret.is_err() {
        let _ = pipeline.set_state(gst::State::Null);
        return Err(anyhow!("set_state Paused gagal"));
    }
    Ok(Active {
        pipeline,
        url: url.to_string(),
        start_ms,
        loop_,
        hardware,
        phase: Phase::Preroll,
        prerolled: false,
        seek_done: false,
    })
}

fn gst_thread(
    cmd_rx: Receiver<MvCmd>,
    latest: Arc<Mutex<Option<VideoFrame>>>,
    status: Arc<Mutex<MvStatus>>,
    proxy: winit::event_loop::EventLoopProxy<UserEvent>,
    prefer_nv: bool,
) {
    let hw_decoder = if prefer_nv {
        None
    } else if gst::ElementFactory::find("vah264dec").is_some() {
        Some("vah264dec")
    } else {
        None
    };
    let mut active: Option<Active> = None;
    let mut hw_allowed = hw_decoder.is_some();
    let generation = Arc::new(AtomicU64::new(0));
    let mut cur_gen = 0u64;

    loop {
        // Commands (non-blocking; loop sleeps 20 ms at the end).
        loop {
            match cmd_rx.try_recv() {
                Ok(MvCmd::Start { url, start_ms, loop_ }) => {
                    cur_gen = generation.fetch_add(1, Ordering::SeqCst) + 1;
                    // Teardown pipeline lama di thread terpisah supaya HTTP Range
                    // yang masih berjalan tidak menunda start track baru.
                    if let Some(a) = active.take() {
                        std::thread::spawn(move || {
                            let _ = a.pipeline.set_state(gst::State::Null);
                        });
                    }
                    if let Ok(mut st) = status.lock() {
                        st.active = false;
                        st.failed = false;
                        st.position_ms = start_ms;
                    }
                    match start_pipeline(&url, start_ms, loop_, hw_allowed, &latest, &proxy, &generation, cur_gen) {
                        Ok(a) => {
                            log::info!("MV pipeline ({}) mulai: {url}", if hw_allowed { "hw" } else { "sw" });
                            active = Some(a);
                        }
                        Err(e) => {
                            log::warn!("MV hardware gagal, fallback software: {e}");
                            hw_allowed = false;
                            match start_pipeline(&url, start_ms, loop_, false, &latest, &proxy, &generation, cur_gen) {
                                Ok(a) => active = Some(a),
                                Err(e2) => {
                                    log::error!("MV software gagal: {e2}");
                                    if let Ok(mut st) = status.lock() { st.failed = true; }
                                    let _ = proxy.send_event(UserEvent::Wake);
                                }
                            }
                        }
                    }
                }
                Ok(MvCmd::Stop) => {
                    generation.fetch_add(1, Ordering::SeqCst);
                    if let Some(a) = active.take() {
                        let _ = a.pipeline.set_state(gst::State::Null);
                    }
                    if let Ok(mut slot) = latest.lock() { *slot = None; }
                    if let Ok(mut st) = status.lock() {
                        st.active = false;
                        st.position_ms = 0.0;
                    }
                    let _ = proxy.send_event(UserEvent::Wake);
                }
                Ok(MvCmd::StopAck(ack)) => {
                    generation.fetch_add(1, Ordering::SeqCst);
                    if let Some(a) = active.take() {
                        let _ = a.pipeline.set_state(gst::State::Null);
                    }
                    if let Ok(mut slot) = latest.lock() { *slot = None; }
                    if let Ok(mut st) = status.lock() {
                        st.active = false;
                        st.position_ms = 0.0;
                    }
                    let _ = ack.send(());
                }
                Ok(MvCmd::Seek { ms }) => {
                    if let Some(a) = active.as_mut() {
                        a.start_ms = ms;
                        if a.phase == Phase::Playing {
                            match a.pipeline.seek_simple(
                                gst::SeekFlags::FLUSH | gst::SeekFlags::ACCURATE,
                                gst::ClockTime::from_mseconds(ms.max(0.0) as u64),
                            ) {
                                Ok(()) => log::debug!("MV seek {:.0} ms diterima", ms),
                                Err(e) => log::warn!("MV seek {:.0} ms gagal: {e}", ms),
                            }
                        }
                    }
                }
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => {
                    if let Some(a) = active.take() {
                        let _ = a.pipeline.set_state(gst::State::Null);
                    }
                    return;
                }
            }
        }

        if let Some(a) = active.as_mut() {
            let mut restart_sw = false;
            if let Some(bus) = a.pipeline.bus() {
                while let Some(msg) =
                    bus.pop_filtered(&[gst::MessageType::Error, gst::MessageType::Eos, gst::MessageType::AsyncDone])
                {
                    match msg.view() {
                        gst::MessageView::Error(err) => {
                            log::warn!("MV bus error ({}): {:?}", if a.hardware { "hw" } else { "sw" }, err.error());
                            if a.hardware {
                                restart_sw = true;
                            } else {
                                if let Ok(mut st) = status.lock() { st.failed = true; st.active = false; }
                            }
                        }
                        gst::MessageView::Eos(_) => {
                            if a.loop_ {
                                let _ = a.pipeline.seek_simple(
                                    gst::SeekFlags::FLUSH | gst::SeekFlags::KEY_UNIT,
                                    gst::ClockTime::from_mseconds(0),
                                );
                            } else if let Ok(mut st) = status.lock() {
                                st.active = false;
                            }
                        }
                        gst::MessageView::AsyncDone(_) => {
                            if a.phase == Phase::Preroll {
                                a.prerolled = true;
                            } else if a.phase == Phase::Seeking {
                                a.seek_done = true;
                            }
                        }
                        _ => {}
                    }
                }
            }
            if restart_sw {
                let (url, start_ms, loop_) = (a.url.clone(), a.start_ms, a.loop_);
                let old = active.take();
                if let Some(o) = old {
                    let _ = o.pipeline.set_state(gst::State::Null);
                }
                // Jangan matikan hardware untuk track berikutnya: error bisa
                // berasal dari stream yang rusak, bukan dari VAAPI.
                match start_pipeline(&url, start_ms, loop_, false, &latest, &proxy, &generation, cur_gen) {
                    Ok(new_a) => active = Some(new_a),
                    Err(e) => {
                        log::error!("MV fallback software gagal: {e}");
                        if let Ok(mut st) = status.lock() { st.failed = true; st.active = false; }
                    }
                }
                continue;
            }
            // State machine: Preroll (PAUSED) -> seek (if offset) -> Playing.
            match a.phase {
                Phase::Preroll if a.prerolled => {
                    if a.start_ms > 50.0 {
                        match a.pipeline.seek_simple(
                            gst::SeekFlags::FLUSH | gst::SeekFlags::ACCURATE,
                            gst::ClockTime::from_mseconds(a.start_ms as u64),
                        ) {
                            Ok(()) => {
                                log::debug!("MV initial seek {:.0} ms diterima", a.start_ms);
                                a.phase = Phase::Seeking;
                                a.seek_done = false;
                            }
                            Err(e) => {
                                log::debug!("MV initial seek ditolak: {e}");
                                a.prerolled = false;
                                // Trigger a fresh preroll signal by re-setting PAUSED.
                                let _ = a.pipeline.set_state(gst::State::Paused);
                            }
                        }
                    } else {
                        let _ = a.pipeline.set_state(gst::State::Playing);
                        a.phase = Phase::Playing;
                        if let Ok(mut st) = status.lock() {
                            st.active = true;
                            st.position_ms = 0.0;
                        }
                        let _ = proxy.send_event(UserEvent::Wake);
                    }
                }
                Phase::Seeking if a.seek_done => {
                    let _ = a.pipeline.set_state(gst::State::Playing);
                    a.phase = Phase::Playing;
                    if let Ok(mut st) = status.lock() {
                        st.active = true;
                        st.position_ms = a.start_ms;
                    }
                    let _ = proxy.send_event(UserEvent::Wake);
                }
                _ => {}
            }
            if a.phase == Phase::Playing {
                if let Some(pos) = a.pipeline.query_position::<gst::ClockTime>() {
                    if let Ok(mut st) = status.lock() {
                        st.position_ms = pos.mseconds() as f64;
                    }
                }
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}
