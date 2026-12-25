// Copyright 2026 AlxcBTW and Claude Code
// SPDX-License-Identifier: Apache-2.0

//! Ink: two chemicals that feed and eat each other (the Gray-Scott model), computed by this crate as a WebAssembly
//! module. The page only draws the picture that `pixels` points at. The module imports nothing.

const SIDE: usize = 96;
const CELLS: usize = SIDE * SIDE;

/// (feed, kill) of the three looks: spots, worms and maze.
const LOOKS: [(f32, f32); 3] = [(0.0367, 0.0649), (0.054, 0.063), (0.029, 0.057)];

struct World {
    u: Vec<f32>,
    v: Vec<f32>,
    next_u: Vec<f32>,
    next_v: Vec<f32>,
    picture: Vec<u32>,
    feed: f32,
    kill: f32,
    random: u64,
}

static mut WORLD: *mut World = std::ptr::null_mut();

fn world() -> &'static mut World {
    // The module has one thread, and `start` runs first, so nothing else holds this.
    unsafe {
        if WORLD.is_null() {
            WORLD = Box::into_raw(Box::new(World {
                u: vec![1.0; CELLS],
                v: vec![0.0; CELLS],
                next_u: vec![1.0; CELLS],
                next_v: vec![0.0; CELLS],
                picture: vec![0; CELLS],
                feed: LOOKS[0].0,
                kill: LOOKS[0].1,
                random: 0x9e37_79b9_7f4a_7c15,
            }));
        }
        &mut *WORLD
    }
}

impl World {
    fn next(&mut self) -> u32 {
        self.random ^= self.random << 13;
        self.random ^= self.random >> 7;
        self.random ^= self.random << 17;
        (self.random >> 32) as u32
    }

    /// A drop of the second chemical, a disc of this radius that wraps around the edges.
    fn drop(&mut self, x: usize, y: usize, radius: usize) {
        let r = radius as isize;
        for dy in -r..=r {
            for dx in -r..=r {
                if dx * dx + dy * dy <= r * r {
                    let at = wrap(y as isize + dy) * SIDE + wrap(x as isize + dx);
                    self.u[at] = 0.5;
                    self.v[at] = 0.25;
                }
            }
        }
    }

    fn step(&mut self) {
        let (feed, kill) = (self.feed, self.kill);
        for y in 0..SIDE {
            let (up, down) = (wrap(y as isize - 1) * SIDE, wrap(y as isize + 1) * SIDE);
            let row = y * SIDE;
            for x in 0..SIDE {
                let (left, right) = (wrap(x as isize - 1), wrap(x as isize + 1));
                let at = row + x;
                let around = |field: &Vec<f32>| {
                    0.2 * (field[up + x] + field[down + x] + field[row + left] + field[row + right])
                        + 0.05 * (field[up + left] + field[up + right] + field[down + left] + field[down + right])
                        - field[at]
                };
                let (u, v) = (self.u[at], self.v[at]);
                let reaction = u * v * v;
                self.next_u[at] = u + 0.2097 * around(&self.u) - reaction + feed * (1.0 - u);
                self.next_v[at] = v + 0.105 * around(&self.v) + reaction - (feed + kill) * v;
            }
        }
        std::mem::swap(&mut self.u, &mut self.next_u);
        std::mem::swap(&mut self.v, &mut self.next_v);
    }

    /// Ink on dark paper: the second chemical from deep blue through teal to amber.
    fn paint(&mut self) {
        for at in 0..CELLS {
            let t = (self.v[at] * 3.4).clamp(0.0, 1.0);
            let (r, g, b) = if t < 0.55 {
                mix((13.0, 17.0, 30.0), (33.0, 108.0, 118.0), t / 0.55)
            } else {
                mix((33.0, 108.0, 118.0), (246.0, 198.0, 108.0), (t - 0.55) / 0.45)
            };
            self.picture[at] = 0xff00_0000 | (b as u32) << 16 | (g as u32) << 8 | r as u32;
        }
    }
}

fn wrap(n: isize) -> usize {
    n.rem_euclid(SIDE as isize) as usize
}

fn mix(a: (f32, f32, f32), b: (f32, f32, f32), t: f32) -> (f32, f32, f32) {
    (a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t, a.2 + (b.2 - a.2) * t)
}

/// Starts again with look 0, 1 or 2, and eight drops where the seed puts them.
pub fn start(look: u32, seed: u32) {
    let world = world();
    let (feed, kill) = LOOKS[look as usize % LOOKS.len()];
    world.feed = feed;
    world.kill = kill;
    world.random = 0x9e37_79b9_7f4a_7c15 ^ (seed as u64) << 20 | 1;
    world.u.fill(1.0);
    world.v.fill(0.0);
    for _ in 0..8 {
        let (x, y) = (world.next() as usize % SIDE, world.next() as usize % SIDE);
        world.drop(x, y, 4);
    }
    world.paint();
}

/// Runs this many steps, then paints.
pub fn run(steps: u32) {
    let world = world();
    for _ in 0..steps {
        world.step();
    }
    world.paint();
}

/// A drop where the pointer is, in cells.
pub fn touch(x: u32, y: u32) {
    let world = world();
    world.drop(x as usize % SIDE, y as usize % SIDE, 3);
    world.paint();
}

/// A drop at a place that the module picks.
pub fn sprinkle() {
    let world = world();
    let (x, y) = (world.next() as usize % SIDE, world.next() as usize % SIDE);
    world.drop(x, y, 4);
    world.paint();
}

/// Where the picture is in the module's memory: `side` times `side` pixels of 4 bytes, red first.
pub fn pixels() -> usize {
    world().picture.as_ptr() as usize
}

pub fn side() -> u32 {
    SIDE as u32
}

/// Refers to what the page calls, since a program has only what its `main` reaches.
pub fn every() -> u8 {
    std::hint::black_box(start as fn(u32, u32));
    std::hint::black_box(run as fn(u32));
    std::hint::black_box(touch as fn(u32, u32));
    std::hint::black_box(sprinkle as fn());
    std::hint::black_box(pixels as fn() -> usize);
    std::hint::black_box(side as fn() -> u32);
    0
}

/// A program has a `main`, which is also where its allocator comes from. A page never calls it.
fn main() {
    every();
}
