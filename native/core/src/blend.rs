//! What a digest of a mesh in a .blend file's bytes needs to know about the other datablocks in them (#406).
use std::collections::{HashMap, HashSet};

/// (offset, code, length) of a block of a .blend file, its head included.
pub type Block = (usize, [u8; 4], usize);

pub const OWN_IDS: [&[u8; 4]; 2] = [b"ME\0\0", b"KE\0\0"]; // the mesh and its shape keys; DATA blocks follow their owner

fn word(raw: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(raw[at..at + 8].try_into().unwrap())
}

/// Each 8-byte word that is a datablock's address in the raw data the mesh points to: its offset and that datablock's
/// number in the file, in the order of the file. 4.5 writes a datablock under another address each time, and the
/// mesh's list of materials is raw data that holds them. `hs`: the length of a block's head, `so`: where its SDNA
/// number is (0: raw data).
pub fn datablock_words(raw: &[u8], blocks: &[Block], hs: usize, so: usize) -> Vec<(usize, u64)> {
    let (mut ids, mut held, mut data, mut own) = (HashMap::new(), HashSet::new(), vec![], false);
    let words = |pos: usize, n: usize| (pos + hs..pos + n - 7).step_by(8);
    for &(pos, code, n) in blocks {
        if &code != b"DATA" {
            own = OWN_IDS.contains(&&code);
            let number = ids.len() as u64 + 1;
            ids.insert(word(raw, pos + 8), number);
            if own {
                held.extend(words(pos, n).map(|at| word(raw, at)));
            }
        }
        if own && raw[pos + so..pos + so + 4] == [0; 4] {
            data.push((pos, n));
        }
    }
    ids.remove(&0);
    let (lo, hi) = (ids.keys().min().copied().unwrap_or(1), ids.keys().max().copied().unwrap_or(0));
    data.retain(|&(pos, _)| held.contains(&word(raw, pos + 8)));
    data.iter()
        .flat_map(|&(pos, n)| words(pos, n))
        .filter_map(|at| {
            let w = word(raw, at);
            // the bounds first: a big mesh's face offsets are such raw data too
            if w < lo || w > hi { None } else { ids.get(&w).map(|&number| (at, number)) }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const LIST: u64 = 0x2000; // where the mesh's list of materials was in memory
    const OTHER: u64 = 0x3000; // raw data nobody points to from the mesh itself

    /// A file with a mesh, its list of two materials, a layer and both materials, as 4.x or 5.x lays it out.
    fn file(new: bool, first: u64, slots: [u64; 2]) -> (Vec<u8>, Vec<Block>, usize, usize) {
        let (hs, so) = if new { (32, 4) } else { (24, 16) };
        let (mut raw, mut blocks) = (vec![0u8; if new { 17 } else { 12 }], vec![]);
        let list: Vec<u8> = slots.iter().flat_map(|a| a.to_le_bytes()).collect();
        let mesh: Vec<u8> = [7, LIST, 0].iter().flat_map(|a: &u64| a.to_le_bytes()).collect();
        for (code, address, sdna, body) in [
            (b"ME\0\0", 0x1000, 9u32, &mesh[..]),
            (b"DATA", LIST, 0, &list[..]),
            (b"DATA", OTHER, 0, &list[..]),
            (b"DATA", LIST + 8, 5, &list[..]), // a struct: snapdigest reads it
            (b"MA\0\0", first, 6, &list[..]),
            (b"DATA", LIST, 0, &list[..]), // a material's own
            (b"MA\0\0", 0x5000, 6, &[1, 2, 3][..]),
            (b"ENDB", 0, 0, &[][..]),
        ] {
            let pos = raw.len();
            raw.resize(pos + hs, 0);
            raw[pos..pos + 4].copy_from_slice(code);
            raw[pos + 8..pos + 16].copy_from_slice(&u64::to_le_bytes(address));
            raw[pos + so..pos + so + 4].copy_from_slice(&sdna.to_le_bytes());
            raw.extend_from_slice(body);
            blocks.push((pos, *code, hs + body.len()));
        }
        (raw, blocks, hs, so)
    }

    fn words(new: bool, first: u64, slots: [u64; 2]) -> Vec<(usize, u64)> {
        let (raw, blocks, hs, so) = file(new, first, slots);
        datablock_words(&raw, &blocks, hs, so)
    }

    #[test]
    fn a_material_is_its_number_wherever_it_was_in_memory() {
        for new in [true, false] {
            let (_, blocks, hs, _) = file(new, 0x4000, [0x4000, 0x5000]);
            let list = blocks[1].0 + hs;
            assert_eq!(words(new, 0x4000, [0x4000, 0x5000]), [(list, 2), (list + 8, 3)]);
            assert_eq!(words(new, 0x7ff6_0000_4000, [0x7ff6_0000_4000, 0x5000]), [(list, 2), (list + 8, 3)]);
            assert_eq!(words(new, 0x4000, [0x5000, 0x4000]), [(list, 3), (list + 8, 2)], "two slots swapped");
            assert_eq!(words(new, 0x4000, [0, 0x5000]), [(list + 8, 3)], "an empty slot stays empty");
            assert_eq!(words(new, 0x4000, [0x4001, 0x4fff]), vec![], "no datablock's address");
        }
    }

    #[test]
    fn a_file_without_a_mesh_has_none() {
        let (raw, blocks, hs, so) = file(true, 0x4000, [0x4000, 0x5000]);
        assert_eq!(datablock_words(&raw, &blocks[4..], hs, so), vec![]);
        assert_eq!(datablock_words(&raw, &[], hs, so), vec![]);
    }
}
