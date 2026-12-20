// Core engine modules shared by all rooms (wayland window/args, wgpu
// compositor for Room 2, inverse-homography input, host state sync).
pub mod compositor;
pub mod host_sync;
pub mod input;
pub mod window;

/// Event loop wakeups shared by bridge/MV/host pollers.
#[derive(Clone, Debug)]
pub enum UserEvent {
    Wake,
    Frame,
}
