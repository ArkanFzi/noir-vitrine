// Pull-mode HTTP Range source for GStreamer.
//
// The bridge serves MV files as fragmented MP4 (fMP4). qtdemux in push mode
// cannot seek fMP4, so we expose random-access byte reads backed by HTTP Range
// requests. qtdemux then runs in pull mode and seeks normally.
use gstreamer as gst;
use gstreamer::glib;
use gstreamer::subclass::prelude::*;
use gstreamer_base::subclass::base_src::BaseSrcImpl;
use gstreamer_base::BaseSrc;
use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::Duration;

const CHUNK: u64 = 128 * 1024;
const MAX_CHUNKS: usize = 40;

struct FetchState {
    url: String,
    total: u64,
    cache: HashMap<u64, Arc<Vec<u8>>>,
    order: VecDeque<u64>,
    fetching: HashSet<u64>,
}

impl Default for FetchState {
    fn default() -> Self {
        Self {
            url: String::new(),
            total: 0,
            cache: HashMap::new(),
            order: VecDeque::new(),
            fetching: HashSet::new(),
        }
    }
}

mod imp {
    use super::*;

    pub struct RangeSrc {
        pub state: Arc<Mutex<FetchState>>,
        pub client: reqwest::blocking::Client,
    }

    impl Default for RangeSrc {
        fn default() -> Self {
            let client = reqwest::blocking::Client::builder()
                .no_proxy()
                .connect_timeout(Duration::from_secs(4))
                .timeout(Duration::from_secs(25))
                .build()
                .unwrap_or_else(|_| reqwest::blocking::Client::new());
            Self {
                state: Arc::new(Mutex::new(FetchState::default())),
                client,
            }
        }
    }

    #[glib::object_subclass]
    impl ObjectSubclass for RangeSrc {
        const NAME: &'static str = "NoirRangeSrc";
        type Type = super::RangeSrc;
        type ParentType = BaseSrc;
    }

    impl ObjectImpl for RangeSrc {}

    impl GstObjectImpl for RangeSrc {}

    impl ElementImpl for RangeSrc {
        fn metadata() -> Option<&'static gst::subclass::ElementMetadata> {
            static METADATA: std::sync::LazyLock<gst::subclass::ElementMetadata> =
                std::sync::LazyLock::new(|| {
                    gst::subclass::ElementMetadata::new(
                        "Noir Range Source",
                        "Source",
                        "HTTP Range pull source for fMP4 MV streams",
                        "Noir",
                    )
                });
            Some(&METADATA)
        }

        fn pad_templates() -> &'static [gst::PadTemplate] {
            static TEMPLATES: std::sync::LazyLock<Vec<gst::PadTemplate>> =
                std::sync::LazyLock::new(|| {
                    let caps = gst::Caps::new_any();
                    vec![gst::PadTemplate::new(
                        "src",
                        gst::PadDirection::Src,
                        gst::PadPresence::Always,
                        &caps,
                    )
                    .unwrap()]
                });
            TEMPLATES.as_slice()
        }
    }

    impl RangeSrc {
        fn fetch(&self, start: u64, end: u64) -> Result<Vec<u8>, String> {
            let url = self
                .state
                .lock()
                .map(|s| s.url.clone())
                .map_err(|_| "state lock".to_string())?;
            let mut last_err = String::new();
            for attempt in 0..4 {
                if attempt > 0 {
                    std::thread::sleep(Duration::from_millis(180 * attempt as u64));
                }
                let resp = match self
                    .client
                    .get(&url)
                    .header(reqwest::header::RANGE, format!("bytes={start}-{end}"))
                    .send()
                {
                    Ok(r) => r,
                    Err(e) => {
                        last_err = format!("request: {e}");
                        continue;
                    }
                };
                let status = resp.status();
                if status != reqwest::StatusCode::PARTIAL_CONTENT
                    && status != reqwest::StatusCode::OK
                {
                    last_err = format!("status {status}");
                    continue;
                }
                let body = match resp.bytes() {
                    Ok(b) => b,
                    Err(e) => {
                        last_err = format!("body: {e}");
                        continue;
                    }
                };
                if status == reqwest::StatusCode::OK && start > 0 {
                    let s = start as usize;
                    if body.len() >= s {
                        return Ok(body[s..].to_vec());
                    }
                    last_err = "server ignored Range".into();
                    continue;
                }
                return Ok(body.to_vec());
            }
            Err(last_err)
        }

        fn get_chunk(&self, ci: u64) -> Result<Arc<Vec<u8>>, gst::FlowError> {
            let (cached, total) = {
                let mut st = self.state.lock().map_err(|_| gst::FlowError::Error)?;
                if let Some(c) = st.cache.get(&ci).cloned() {
                    if let Some(pos) = st.order.iter().position(|k| *k == ci) {
                        st.order.remove(pos);
                    }
                    st.order.push_back(ci);
                    return Ok(c);
                }
                (None::<Arc<Vec<u8>>>, st.total)
            };
            let _ = cached;
            let start = ci * CHUNK;
            if start >= total {
                return Err(gst::FlowError::Eos);
            }
            let end = (start + CHUNK).min(total) - 1;
            let data = self
                .fetch(start, end)
                .map_err(|e| {
                    log::warn!("range fetch {start}-{end} gagal: {e}");
                    gst::FlowError::Error
                })?;
            let data = Arc::new(data);
            {
                let mut st = self.state.lock().map_err(|_| gst::FlowError::Error)?;
                st.cache.insert(ci, data.clone());
                st.order.push_back(ci);
                while st.order.len() > MAX_CHUNKS {
                    if let Some(old) = st.order.pop_front() {
                        st.cache.remove(&old);
                    }
                }
            }
            // Prefetch the next chunk in the background so sequential play
            // does not stall on every chunk boundary.
            self.prefetch(ci + 1);
            Ok(data)
        }

        fn prefetch(&self, ci: u64) {
            let (url, total) = {
                let mut st = match self.state.lock() {
                    Ok(s) => s,
                    Err(_) => return,
                };
                if st.cache.contains_key(&ci) || st.fetching.contains(&ci) {
                    return;
                }
                let start = ci * CHUNK;
                if start >= st.total {
                    return;
                }
                st.fetching.insert(ci);
                (st.url.clone(), st.total)
            };
            let state = self.state.clone();
            let client = self.client.clone();
            std::thread::spawn(move || {
                let start = ci * CHUNK;
                let end = (start + CHUNK).min(total) - 1;
                let res = client
                    .get(&url)
                    .header(reqwest::header::RANGE, format!("bytes={start}-{end}"))
                    .send()
                    .ok()
                    .and_then(|r| {
                        let status = r.status();
                        if status == reqwest::StatusCode::PARTIAL_CONTENT
                            || status == reqwest::StatusCode::OK
                        {
                            r.bytes().ok().map(|b| b.to_vec())
                        } else {
                            None
                        }
                    });
                if let Ok(mut st) = state.lock() {
                    st.fetching.remove(&ci);
                    if let Some(bytes) = res {
                        if !bytes.is_empty() {
                            st.cache.insert(ci, Arc::new(bytes));
                            st.order.push_back(ci);
                            while st.order.len() > MAX_CHUNKS {
                                if let Some(old) = st.order.pop_front() {
                                    st.cache.remove(&old);
                                }
                            }
                        }
                    }
                }
            });
        }
    }

    impl BaseSrcImpl for RangeSrc {
        fn start(&self) -> Result<(), gst::ErrorMessage> {
            let url = self
                .state
                .lock()
                .map_err(|_| gst::error_msg!(gst::ResourceError::Failed, ["state lock"]))?
                .url
                .clone();
            if url.is_empty() {
                return Err(gst::error_msg!(gst::ResourceError::Failed, ["url kosong"]));
            }
            {
                let mut st = self
                    .state
                    .lock()
                    .map_err(|_| gst::error_msg!(gst::ResourceError::Failed, ["state lock"]))?;
                st.total = 0;
                st.cache.clear();
                st.order.clear();
                st.fetching.clear();
            }
            let resp = self
                .client
                .get(&url)
                .header(reqwest::header::RANGE, "bytes=0-0")
                .send()
                .map_err(|e| {
                    gst::error_msg!(gst::ResourceError::OpenRead, ["request range: {}", e])
                })?;
            if !resp.status().is_success() {
                return Err(gst::error_msg!(
                    gst::ResourceError::OpenRead,
                    ["status {}", resp.status()]
                ));
            }
            let total = resp
                .headers()
                .get(reqwest::header::CONTENT_RANGE)
                .and_then(|v| v.to_str().ok())
                .and_then(|s| s.rsplit('/').next())
                .and_then(|s| s.trim().parse::<u64>().ok())
                .or_else(|| {
                    resp.headers()
                        .get(reqwest::header::CONTENT_LENGTH)
                        .and_then(|v| v.to_str().ok())
                        .and_then(|s| s.trim().parse::<u64>().ok())
                })
                .unwrap_or(0);
            if total == 0 {
                return Err(gst::error_msg!(
                    gst::ResourceError::OpenRead,
                    ["ukuran stream tidak diketahui"]
                ));
            }
            let mut st = self
                .state
                .lock()
                .map_err(|_| gst::error_msg!(gst::ResourceError::Failed, ["state lock"]))?;
            st.total = total;
            log::debug!("range source siap: total={total} bytes");
            Ok(())
        }

        fn stop(&self) -> Result<(), gst::ErrorMessage> {
            if let Ok(mut st) = self.state.lock() {
                st.cache.clear();
                st.order.clear();
                st.fetching.clear();
            }
            Ok(())
        }

        fn is_seekable(&self) -> bool {
            true
        }

        fn size(&self) -> Option<u64> {
            let total = self.state.lock().ok().map(|s| s.total).unwrap_or(0);
            if total > 0 {
                Some(total)
            } else {
                None
            }
        }

        fn fill(
            &self,
            offset: u64,
            length: u32,
            buffer: &mut gst::BufferRef,
        ) -> Result<gst::FlowSuccess, gst::FlowError> {
            let total = self
                .state
                .lock()
                .map(|s| s.total)
                .map_err(|_| gst::FlowError::Error)?;
            if total == 0 || offset >= total {
                return Err(gst::FlowError::Eos);
            }
            let want = ((total - offset).min(length as u64)) as usize;
            if want == 0 {
                return Err(gst::FlowError::Eos);
            }
            let mut out = Vec::with_capacity(want);
            let mut pos = offset;
            while out.len() < want {
                let ci = pos / CHUNK;
                let chunk = self.get_chunk(ci)?;
                let off = (pos - ci * CHUNK) as usize;
                if off >= chunk.len() {
                    return Err(gst::FlowError::Error);
                }
                let take = (chunk.len() - off).min(want - out.len());
                out.extend_from_slice(&chunk[off..off + take]);
                pos += take as u64;
            }
            let n = out.len();
            buffer.set_size(n);
            buffer
                .copy_from_slice(0, &out)
                .map_err(|_| gst::FlowError::Error)?;
            Ok(gst::FlowSuccess::Ok)
        }
    }
}

glib::wrapper! {
    pub struct RangeSrc(ObjectSubclass<imp::RangeSrc>)
        @extends BaseSrc, gst::Element, gst::Object;
}

impl RangeSrc {
    pub fn new(url: &str) -> Self {
        let obj: Self = glib::Object::builder().build();
        if let Ok(mut st) = obj.imp().state.lock() {
            st.url = url.to_string();
        }
        obj
    }
}
