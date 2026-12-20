// Room 3 wgpu compositor: 4-phase base blend + inverse-homography overlays
// (OLED, desk touchscreen, two titanium pillar LED panels).
use crate::core::input::{inverse_homography_rows, Quad};
use crate::core::window::Meta;
use anyhow::{anyhow, Context, Result};
use bytemuck::{Pod, Zeroable};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tiny_skia::Pixmap;
use winit::window::Window;

const IMG_W: f32 = 1958.0;
const IMG_H: f32 = 1102.0;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Default)]
struct Globals {
    parallax: [f32; 4],
    phase: [f32; 4],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Default)]
struct QuadUniform {
    inv: [[f32; 4]; 3],
    params: [f32; 4],
}

const BASE_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var tex_a: texture_2d<f32>;
@group(0) @binding(3) var tex_b: texture_2d<f32>;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

@fragment fn fs_main(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let img = scene + vec2<f32>(19.0, 11.0);
  let uv = clamp(img / vec2<f32>(1958.0, 1102.0), vec2<f32>(0.0), vec2<f32>(1.0));
  let a = textureSample(tex_a, samp, uv);
  let b = textureSample(tex_b, samp, uv);
  let c = mix(a, b, g.phase.x);
  return vec4<f32>(c.rgb, 1.0);
}
"#;

const OVERLAY_SHADER: &str = r#"
struct Globals {
  parallax: vec4<f32>,
  phase: vec4<f32>,
};
struct QuadUniform {
  inv: array<vec4<f32>, 3>,
  params: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var samp: sampler;
@group(0) @binding(2) var<uniform> q: QuadUniform;
@group(0) @binding(3) var tex: texture_2d<f32>;
@group(0) @binding(4) var fg_mask: texture_2d<f32>;
@group(0) @binding(5) var front_mask: texture_2d<f32>;

@vertex fn vs_main(@builtin(vertex_index) vi: u32) -> @builtin(position) vec4<f32> {
  var p = vec2<f32>(-1.0, -1.0);
  if (vi == 1u) { p = vec2<f32>(3.0, -1.0); }
  else if (vi == 2u) { p = vec2<f32>(-1.0, 3.0); }
  return vec4<f32>(p, 0.0, 1.0);
}

@fragment fn fs_main(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
  let ndc = vec2<f32>(pos.x / g.parallax.z * 2.0 - 1.0, 1.0 - pos.y / g.parallax.w * 2.0);
  let refpx = vec2<f32>((ndc.x * 0.5 + 0.5) * 1920.0, (0.5 - ndc.y * 0.5) * 1080.0);
  let scene = refpx - g.parallax.xy;
  let np = scene / vec2<f32>(1920.0, 1080.0);
  let p = vec3<f32>(np, 1.0);
  let uvh = vec3<f32>(dot(q.inv[0].xyz, p), dot(q.inv[1].xyz, p), dot(q.inv[2].xyz, p));
  if (abs(uvh.z) < 1e-8) { discard; }
  let e = uvh.xy / uvh.z;
  if (e.x < 0.0 || e.x > 1.0 || e.y < 0.0 || e.y > 1.0) { discard; }
  var col = textureSample(tex, samp, e) * q.params.x;
  // mask UV follows the base image mapping (overscan 1958x1102)
  let muv = clamp((scene + vec2<f32>(19.0, 11.0)) / vec2<f32>(1958.0, 1102.0),
                  vec2<f32>(0.0), vec2<f32>(1.0));
  // back-wall overlays are occluded by the console desk + chairs silhouette
  if (q.params.y > 0.5) {
    let m = textureSample(fg_mask, samp, muv).r;
    col = col * (1.0 - smoothstep(0.30, 0.60, m));
  }
  // desk overlay is occluded by the front (chairs) silhouette if it crosses
  if (q.params.z > 0.5) {
    let fm = textureSample(front_mask, samp, muv).r;
    col = col * (1.0 - smoothstep(0.30, 0.60, fm));
  }
  return col;
}
"#;

struct TexEntry {
    texture: wgpu::Texture,
    view: wgpu::TextureView,
    width: u32,
    height: u32,
    mips: u32,
}

fn align_up(v: u32, align: u32) -> u32 {
    (v + align - 1) / align * align
}

fn mip_count(w: u32, h: u32) -> u32 {
    let m = w.max(h).max(1);
    32 - m.leading_zeros()
}

fn create_tex(device: &wgpu::Device, width: u32, height: u32, format: wgpu::TextureFormat) -> TexEntry {
    let mips = mip_count(width, height);
    let tex = device.create_texture(&wgpu::TextureDescriptor {
        label: Some("lab-tex"),
        size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
        mip_level_count: mips,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    let view = tex.create_view(&wgpu::TextureViewDescriptor::default());
    TexEntry { texture: tex, view, width, height, mips }
}

fn write_plane(queue: &wgpu::Queue, tex: &wgpu::Texture, data: &[u8], w: u32, h: u32, level: u32) {
    let row_src = (w * 4) as usize;
    let copy = wgpu::ImageCopyTexture {
        texture: tex,
        mip_level: level,
        origin: wgpu::Origin3d::ZERO,
        aspect: wgpu::TextureAspect::All,
    };
    let extent = wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 };
    if row_src % 256 == 0 && data.len() >= row_src * h as usize {
        queue.write_texture(
            copy,
            &data[..row_src * h as usize],
            wgpu::ImageDataLayout { offset: 0, bytes_per_row: Some(row_src as u32), rows_per_image: Some(h) },
            extent,
        );
        return;
    }
    let bpr = align_up(w * 4, 256) as usize;
    let mut padded = vec![0u8; bpr * h as usize];
    for y in 0..h as usize {
        let s = y * row_src;
        padded[y * bpr..y * bpr + row_src].copy_from_slice(&data[s..s + row_src]);
    }
    queue.write_texture(
        copy,
        &padded,
        wgpu::ImageDataLayout { offset: 0, bytes_per_row: Some(bpr as u32), rows_per_image: Some(h) },
        extent,
    );
}

fn downsample_2x(src: &[u8], w: u32, h: u32) -> (Vec<u8>, u32, u32) {
    let nw = (w / 2).max(1);
    let nh = (h / 2).max(1);
    let mut out = vec![0u8; (nw * nh * 4) as usize];
    for y in 0..nh {
        for x in 0..nw {
            let x0 = (x * 2).min(w - 1);
            let x1 = (x * 2 + 1).min(w - 1);
            let y0 = (y * 2).min(h - 1);
            let y1 = (y * 2 + 1).min(h - 1);
            for c in 0..4 {
                let p00 = src[((y0 * w + x0) * 4 + c) as usize] as u32;
                let p10 = src[((y0 * w + x1) * 4 + c) as usize] as u32;
                let p01 = src[((y1 * w + x0) * 4 + c) as usize] as u32;
                let p11 = src[((y1 * w + x1) * 4 + c) as usize] as u32;
                out[((y * nw + x) * 4 + c) as usize] = ((p00 + p10 + p01 + p11 + 2) / 4) as u8;
            }
        }
    }
    (out, nw, nh)
}

fn write_rgba_levels(queue: &wgpu::Queue, entry: &TexEntry, rgba: &[u8]) {
    let mut cur = rgba.to_vec();
    let mut w = entry.width;
    let mut h = entry.height;
    for level in 0..entry.mips {
        write_plane(queue, &entry.texture, &cur, w, h, level);
        if level + 1 < entry.mips {
            let (next, nw, nh) = downsample_2x(&cur, w, h);
            cur = next;
            w = nw;
            h = nh;
        }
    }
}

fn upload_rgba(device: &wgpu::Device, queue: &wgpu::Queue, width: u32, height: u32, rgba: &[u8]) -> TexEntry {
    let entry = create_tex(device, width, height, wgpu::TextureFormat::Rgba8Unorm);
    write_rgba_levels(queue, &entry, rgba);
    entry
}

fn load_image_entry(device: &wgpu::Device, queue: &wgpu::Queue, path: &Path) -> Result<TexEntry> {
    let img = image::open(path).with_context(|| format!("buka {}", path.display()))?;
    let rgba = img.to_rgba8();
    let (w, h) = (rgba.width(), rgba.height());
    Ok(upload_rgba(device, queue, w, h, rgba.as_raw()))
}

fn blend_premul() -> Option<wgpu::BlendState> {
    Some(wgpu::BlendState {
        color: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
        alpha: wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha,
            operation: wgpu::BlendOperation::Add,
        },
    })
}

fn identity_inv() -> [[f32; 4]; 3] {
    [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
}

fn quad_inv(meta: &Meta, key: &str) -> [[f32; 4]; 3] {
    meta.surface(key)
        .map(|q: Quad| inverse_homography_rows(&q))
        .unwrap_or_else(identity_inv)
}

pub const OVERLAY_OLED: usize = 0;
pub const OVERLAY_DESK: usize = 1;
pub const OVERLAY_PILLAR_LOCAL: usize = 2;
pub const OVERLAY_PILLAR_OCI: usize = 3;
pub const OVERLAY_TAIL: usize = 4;
const OVERLAY_COUNT: usize = 5;
const OVERLAY_KEYS: [&str; OVERLAY_COUNT] =
    ["oled", "desk_ui", "pillar_local", "pillar_oci", "tailscale_line"];
// Back-to-front draw order: base room -> back-wall overlays (wall overlays
// are masked by lab-fg-mask.png so they never leak over the desk/chairs) ->
// foreground desk_console (masked by the chairs-only front mask).
const OVERLAY_ORDER: [usize; OVERLAY_COUNT] =
    [OVERLAY_OLED, OVERLAY_TAIL, OVERLAY_PILLAR_LOCAL, OVERLAY_PILLAR_OCI, OVERLAY_DESK];

pub struct LabRenderer {
    surface: Option<wgpu::Surface<'static>>,
    device: wgpu::Device,
    queue: wgpu::Queue,
    config: wgpu::SurfaceConfiguration,
    frames_dir: PathBuf,
    sampler: wgpu::Sampler,
    globals_buf: wgpu::Buffer,
    globals: Globals,
    base_layout: wgpu::BindGroupLayout,
    overlay_layout: wgpu::BindGroupLayout,
    base_pipe: wgpu::RenderPipeline,
    overlay_pipe: wgpu::RenderPipeline,
    phases: HashMap<String, TexEntry>,
    base_bind: Option<wgpu::BindGroup>,
    overlays: [Option<TexEntry>; OVERLAY_COUNT],
    overlay_binds: [Option<wgpu::BindGroup>; OVERLAY_COUNT],
    overlay_uniform_bufs: [wgpu::Buffer; OVERLAY_COUNT],
    overlay_uniforms: [QuadUniform; OVERLAY_COUNT],
    fg_mask: TexEntry,
    front_mask: TexEntry,
    pub adapter_name: String,
}

impl LabRenderer {
    pub fn new(window: Option<Arc<Window>>, frames_dir: &Path, meta: &Meta, gpu_pref: &str) -> Result<Self> {
        let instance = wgpu::Instance::new(wgpu::InstanceDescriptor {
            backends: wgpu::Backends::VULKAN,
            flags: wgpu::InstanceFlags::default(),
            dx12_shader_compiler: wgpu::Dx12Compiler::Fxc,
            gles_minor_version: wgpu::Gles3MinorVersion::Automatic,
        });
        let adapters = instance.enumerate_adapters(wgpu::Backends::VULKAN);
        if adapters.is_empty() {
            return Err(anyhow!("tidak ada adapter Vulkan"));
        }
        let want_nv = gpu_pref.eq_ignore_ascii_case("nvidia");
        let pick = adapters
            .iter()
            .find(|a| {
                let name = a.get_info().name.to_lowercase();
                if want_nv { name.contains("nvidia") } else { name.contains("intel") }
            })
            .or_else(|| adapters.iter().find(|a| !a.get_info().name.to_lowercase().contains("llvmpipe")))
            .unwrap_or(&adapters[0]);
        let info = pick.get_info();
        let adapter_name = format!("{} ({:?})", info.name, info.backend);
        log::info!("lab wgpu adapter: {adapter_name} gpu_pref={gpu_pref}");
        let (device, queue) = pollster_block_on(pick.request_device(
            &wgpu::DeviceDescriptor {
                label: Some("noir-lab-device"),
                required_features: wgpu::Features::empty(),
                required_limits: wgpu::Limits::default(),
            },
            None,
        ))
        .map_err(|e| anyhow!("request_device: {e}"))?;

        let (surface, format, mut width, mut height) = match window {
            Some(win) => {
                let surface = instance.create_surface(win.clone()).map_err(|e| anyhow!("create_surface: {e}"))?;
                let caps = surface.get_capabilities(pick);
                let size = win.inner_size();
                let format = caps
                    .formats
                    .iter()
                    .copied()
                    .find(|f| matches!(f, wgpu::TextureFormat::Bgra8Unorm | wgpu::TextureFormat::Rgba8Unorm))
                    .unwrap_or(caps.formats[0]);
                (Some(surface), format, size.width.max(1), size.height.max(1))
            }
            None => (None, wgpu::TextureFormat::Rgba8Unorm, 1920, 1080),
        };
        if width == 0 { width = 1; }
        if height == 0 { height = 1; }
        let config = wgpu::SurfaceConfiguration {
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT,
            format,
            width,
            height,
            present_mode: wgpu::PresentMode::Fifo,
            alpha_mode: wgpu::CompositeAlphaMode::Auto,
            view_formats: vec![],
            desired_maximum_frame_latency: 2,
        };
        if let Some(s) = &surface {
            s.configure(&device, &config);
        }

        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("lab-sampler"),
            address_mode_u: wgpu::AddressMode::ClampToEdge,
            address_mode_v: wgpu::AddressMode::ClampToEdge,
            address_mode_w: wgpu::AddressMode::ClampToEdge,
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            mipmap_filter: wgpu::FilterMode::Linear,
            anisotropy_clamp: 16,
            ..Default::default()
        });

        let globals_buf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("lab-globals"),
            size: std::mem::size_of::<Globals>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let make_ubuf = |label: &str| {
            device.create_buffer(&wgpu::BufferDescriptor {
                label: Some(label),
                size: std::mem::size_of::<QuadUniform>() as u64,
                usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
                mapped_at_creation: false,
            })
        };
        let overlay_uniform_bufs = [
            make_ubuf("lab-q-oled"),
            make_ubuf("lab-q-desk"),
            make_ubuf("lab-q-pillar-local"),
            make_ubuf("lab-q-pillar-oci"),
            make_ubuf("lab-q-tail"),
        ];
        let overlay_uniforms: [QuadUniform; OVERLAY_COUNT] = std::array::from_fn(|i| {
            let wall = i != OVERLAY_DESK;
            QuadUniform {
                inv: quad_inv(meta, OVERLAY_KEYS[i]),
                params: [
                    1.0,
                    if wall { 1.0 } else { 0.0 },
                    if i == OVERLAY_DESK { 1.0 } else { 0.0 },
                    0.0,
                ],
            }
        });
        for i in 0..OVERLAY_COUNT {
            queue.write_buffer(&overlay_uniform_bufs[i], 0, bytemuck::bytes_of(&overlay_uniforms[i]));
        }
        queue.write_buffer(&globals_buf, 0, bytemuck::bytes_of(&Globals::default()));

        let uniform_entry = |binding: u32, vis: wgpu::ShaderStages| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: vis,
            ty: wgpu::BindingType::Buffer {
                ty: wgpu::BufferBindingType::Uniform,
                has_dynamic_offset: false,
                min_binding_size: None,
            },
            count: None,
        };
        let sampler_entry = |binding: u32, vis: wgpu::ShaderStages| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: vis,
            ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
            count: None,
        };
        let tex_entry = |binding: u32, vis: wgpu::ShaderStages| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: vis,
            ty: wgpu::BindingType::Texture {
                sample_type: wgpu::TextureSampleType::Float { filterable: true },
                view_dimension: wgpu::TextureViewDimension::D2,
                multisampled: false,
            },
            count: None,
        };
        let fr = wgpu::ShaderStages::FRAGMENT;
        let base_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("lab-base-layout"),
            entries: &[uniform_entry(0, fr), sampler_entry(1, fr), tex_entry(2, fr), tex_entry(3, fr)],
        });
        let overlay_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("lab-overlay-layout"),
            entries: &[
                uniform_entry(0, fr),
                sampler_entry(1, fr),
                uniform_entry(2, fr),
                tex_entry(3, fr),
                tex_entry(4, fr),
                tex_entry(5, fr),
            ],
        });
        let load_mask = |file: &str| -> Result<TexEntry> {
            let path = frames_dir.join(file);
            if path.exists() {
                load_image_entry(&device, &queue, &path)
            } else {
                log::warn!("mask {} tidak ada, occlusion dimatikan", path.display());
                Ok(upload_rgba(&device, &queue, 1, 1, &[0, 0, 0, 255]))
            }
        };
        let fg_mask = load_mask("lab-fg-mask.png")?;
        let front_mask = load_mask("lab-fg-front-mask.png")?;

        let make_pipe = |label: &str, shader: &str, layout: &wgpu::BindGroupLayout, blend: Option<wgpu::BlendState>| {
            let module = device.create_shader_module(wgpu::ShaderModuleDescriptor {
                label: Some(label),
                source: wgpu::ShaderSource::Wgsl(shader.into()),
            });
            let pipe_layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
                label: Some(label),
                bind_group_layouts: &[layout],
                push_constant_ranges: &[],
            });
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(label),
                layout: Some(&pipe_layout),
                vertex: wgpu::VertexState {
                    module: &module,
                    entry_point: "vs_main",
                    compilation_options: Default::default(),
                    buffers: &[],
                },
                fragment: Some(wgpu::FragmentState {
                    module: &module,
                    entry_point: "fs_main",
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState {
                        format,
                        blend,
                        write_mask: wgpu::ColorWrites::ALL,
                    })],
                }),
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                multiview: None,
            })
        };
        let base_pipe = make_pipe("lab-base", BASE_SHADER, &base_layout, None);
        let overlay_pipe = make_pipe("lab-overlay", OVERLAY_SHADER, &overlay_layout, blend_premul());

        Ok(Self {
            surface,
            device,
            queue,
            config,
            frames_dir: frames_dir.to_path_buf(),
            sampler,
            globals_buf,
            globals: Globals::default(),
            base_layout,
            overlay_layout,
            base_pipe,
            overlay_pipe,
            phases: HashMap::new(),
            base_bind: None,
            overlays: std::array::from_fn(|_| None),
            overlay_binds: std::array::from_fn(|_| None),
            overlay_uniform_bufs,
            overlay_uniforms,
            fg_mask,
            front_mask,
            adapter_name,
        })
    }

    pub fn resize(&mut self, width: u32, height: u32) {
        if width == 0 || height == 0 {
            return;
        }
        self.config.width = width;
        self.config.height = height;
        if let Some(s) = &self.surface {
            s.configure(&self.device, &self.config);
        }
    }

    pub fn set_parallax(&mut self, px: f32, py: f32) {
        self.globals.parallax[0] = px;
        self.globals.parallax[1] = py;
    }

    fn ensure_phase(&mut self, name: &str) -> Result<()> {
        if self.phases.contains_key(name) {
            return Ok(());
        }
        let file = if name.ends_with(".png") { name.to_string() } else { format!("lab-{name}.png") };
        let path = self.frames_dir.join(file);
        let entry = load_image_entry(&self.device, &self.queue, &path)?;
        self.phases.insert(name.to_string(), entry);
        Ok(())
    }

    pub fn set_phase(&mut self, a: &str, b: &str, mix: f32) -> Result<()> {
        self.ensure_phase(a)?;
        self.ensure_phase(b)?;
        let ta = &self.phases[a];
        let tb = &self.phases[b];
        let bind = self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("lab-base-bind"),
            layout: &self.base_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(&ta.view) },
                wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&tb.view) },
            ],
        });
        self.base_bind = Some(bind);
        self.globals.phase[0] = mix.clamp(0.0, 1.0);
        Ok(())
    }

    fn update_overlay(&mut self, idx: usize, pix: &Pixmap) {
        let w = pix.width();
        let h = pix.height();
        let data = pix.data();
        let need_new = match &self.overlays[idx] {
            Some(e) => e.width != w || e.height != h,
            None => true,
        };
        if need_new {
            let e = create_tex(&self.device, w, h, wgpu::TextureFormat::Rgba8Unorm);
            write_rgba_levels(&self.queue, &e, data);
            let bind = self.device.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("lab-overlay-bind"),
                layout: &self.overlay_layout,
                entries: &[
                    wgpu::BindGroupEntry { binding: 0, resource: self.globals_buf.as_entire_binding() },
                    wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&self.sampler) },
                    wgpu::BindGroupEntry { binding: 2, resource: self.overlay_uniform_bufs[idx].as_entire_binding() },
                    wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&e.view) },
                    wgpu::BindGroupEntry { binding: 4, resource: wgpu::BindingResource::TextureView(&self.fg_mask.view) },
                    wgpu::BindGroupEntry { binding: 5, resource: wgpu::BindingResource::TextureView(&self.front_mask.view) },
                ],
            });
            self.overlays[idx] = Some(e);
            self.overlay_binds[idx] = Some(bind);
        } else if let Some(e) = &self.overlays[idx] {
            write_rgba_levels(&self.queue, e, data);
        }
    }

    pub fn set_oled(&mut self, pix: &Pixmap) { self.update_overlay(OVERLAY_OLED, pix); }
    pub fn set_desk(&mut self, pix: &Pixmap) { self.update_overlay(OVERLAY_DESK, pix); }
    pub fn set_pillar_local(&mut self, pix: &Pixmap) { self.update_overlay(OVERLAY_PILLAR_LOCAL, pix); }
    pub fn set_pillar_oci(&mut self, pix: &Pixmap) { self.update_overlay(OVERLAY_PILLAR_OCI, pix); }
    pub fn set_tail_overlay(&mut self, pix: &Pixmap) { self.update_overlay(OVERLAY_TAIL, pix); }

    fn update_frame_uniforms(&mut self, width: u32, height: u32, mix: f32) {
        self.globals.parallax[2] = width.max(1) as f32;
        self.globals.parallax[3] = height.max(1) as f32;
        self.globals.phase[0] = mix.clamp(0.0, 1.0);
        self.queue.write_buffer(&self.globals_buf, 0, bytemuck::bytes_of(&self.globals));
        for i in 0..OVERLAY_COUNT {
            self.overlay_uniforms[i].params[0] = 1.0;
            self.queue.write_buffer(&self.overlay_uniform_bufs[i], 0, bytemuck::bytes_of(&self.overlay_uniforms[i]));
        }
    }

    fn draw_scene<'a>(&'a self, pass: &mut wgpu::RenderPass<'a>) {
        if let Some(bg) = &self.base_bind {
            pass.set_pipeline(&self.base_pipe);
            pass.set_bind_group(0, bg, &[]);
            pass.draw(0..3, 0..1);
        }
        for idx in OVERLAY_ORDER {
            if let Some(bg) = &self.overlay_binds[idx] {
                pass.set_pipeline(&self.overlay_pipe);
                pass.set_bind_group(0, bg, &[]);
                pass.draw(0..3, 0..1);
            }
        }
    }

    pub fn render(&mut self, width: u32, height: u32, mix: f32) -> Result<()> {
        self.update_frame_uniforms(width, height, mix);
        let Some(surface) = &self.surface else {
            return Err(anyhow!("mode headless tidak bisa render ke surface"));
        };
        let frame = match surface.get_current_texture() {
            Ok(f) => f,
            Err(wgpu::SurfaceError::Lost | wgpu::SurfaceError::Outdated) => {
                surface.configure(&self.device, &self.config);
                return Ok(());
            }
            Err(e) => return Err(anyhow!("surface: {e}")),
        };
        let view = frame.texture.create_view(&wgpu::TextureViewDescriptor::default());
        let mut encoder = self.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("lab-enc") });
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("lab-pass"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
            });
            self.draw_scene(&mut pass);
        }
        self.queue.submit(Some(encoder.finish()));
        frame.present();
        Ok(())
    }

    pub fn save_png(&mut self, path: &Path, width: u32, height: u32, mix: f32) -> Result<()> {
        self.update_frame_uniforms(width, height, mix);
        let target_format = self.config.format;
        let tex2 = self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("lab-shot"),
            size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: target_format,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
        });
        let view = tex2.create_view(&wgpu::TextureViewDescriptor::default());
        let mut encoder = self.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("lab-shot-enc") });
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("lab-shot-pass"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
            });
            self.draw_scene(&mut pass);
        }
        let bpr = align_up(width * 4, 256);
        let buffer = self.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("lab-shot-readback"),
            size: (bpr * height) as u64,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        encoder.copy_texture_to_buffer(
            wgpu::ImageCopyTexture { texture: &tex2, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            wgpu::ImageCopyBuffer {
                buffer: &buffer,
                layout: wgpu::ImageDataLayout { offset: 0, bytes_per_row: Some(bpr), rows_per_image: Some(height) },
            },
            wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
        );
        self.queue.submit(Some(encoder.finish()));
        let slice = buffer.slice(..);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |res| { let _ = tx.send(res); });
        self.device.poll(wgpu::Maintain::Wait);
        rx.recv().map_err(|e| anyhow!("map recv: {e}"))?
            .map_err(|e| anyhow!("map: {e}"))?;
        let data = slice.get_mapped_range();
        let mut out = vec![0u8; (width * height * 4) as usize];
        for y in 0..height as usize {
            let s = y * bpr as usize;
            let d = y * width as usize * 4;
            out[d..d + width as usize * 4].copy_from_slice(&data[s..s + width as usize * 4]);
        }
        drop(data);
        buffer.unmap();
        if target_format == wgpu::TextureFormat::Bgra8Unorm {
            for px in out.chunks_exact_mut(4) {
                px.swap(0, 2);
            }
        }
        let img = image::RgbaImage::from_raw(width, height, out).ok_or_else(|| anyhow!("rgba buffer"))?;
        img.save(path).with_context(|| format!("simpan {}", path.display()))?;
        Ok(())
    }
}

fn pollster_block_on<F: std::future::Future>(fut: F) -> F::Output {
    use std::task::{Context, Poll, RawWaker, RawWakerVTable, Waker};
    fn raw_waker() -> RawWaker {
        fn no_op(_: *const ()) {}
        fn clone(_: *const ()) -> RawWaker { raw_waker() }
        static VTABLE: RawWakerVTable = RawWakerVTable::new(clone, no_op, no_op, no_op);
        RawWaker::new(std::ptr::null(), &VTABLE)
    }
    let waker = unsafe { Waker::from_raw(raw_waker()) };
    let mut cx = Context::from_waker(&waker);
    let mut fut = Box::pin(fut);
    loop {
        match fut.as_mut().poll(&mut cx) {
            Poll::Ready(v) => return v,
            Poll::Pending => std::thread::yield_now(),
        }
    }
}
