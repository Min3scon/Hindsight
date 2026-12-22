A = ee6f61c (0.22.0 wheel)
B = 138-run1 (24.10 at 16b7382, engine built locally on PYTHONPATH, no version bump)
3 rounds, alternating A B per scenario group; min = best of all rounds, med = median of the rounds' medians; ratio < 1: B is faster/smaller.

| scenario | ee6f61c min | ee6f61c med | 138-run1 min | 138-run1 med | 138-run1/ee6f61c min | 138-run1/ee6f61c med | spread ee6f61c | spread 138-run1 |
|---|---|---|---|---|---|---|---|---|
| movie_addon_ms_per_frame_100k | 0.6025 | 0.663 | 0.6103 | 0.6563 | 1.013 | 0.9899 | 9% | 7% |
| movie_frame_set_ms_per_frame_100k | 6.419 | 7.363 | 6.641 | 7.343 | 1.034 | 0.9973 | 10% | 8% |
