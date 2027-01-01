# rtl

Production RTL of the FIR → FFT chain. Top level: `dsp_chain`.

| Source | Contents |
|---|---|
| `dsp_chain.sv` | Top level: FIR, then the FFT stream wrapper |
| `fir32.sv` | 32-tap programmable FIR, coefficient banks, register bus |
| `fft_reorder_sram.sv` | FFT reorder buffer in two `RM_IHPSG13_1P_256x48_c2_bm_bist` macros |
| `params/` | FFT parameter file for the pinned upstream generator |
| `build.py` | Assembles the full source set |

The FFT is not checked in. `build.py` generates it from the pinned
[`sky130-dsp-fft`](https://github.com/2AMLogic/sky130-dsp-fft/tree/8f494934badf32b5900df83c4e80617b8ca66405)
and refuses any other revision:

```sh
python3 rtl/build.py UPSTREAM OUT    # writes the sources and OUT/filelist.f
```

Its arithmetic is unchanged. Exact-count substitutions replace the generated
reorder buffer and FFT output register with the SRAM wrapper (the macro's
synchronous read is the output register), and widen the four data ports of the
upstream stream wrapper to 20 bits. Synthesis needs `filelist.f` plus a black
box or Liberty view of the SRAM macro.

## Interface

- `clk`, and `rst`: synchronous, active high.
- `in_valid` / `in_ready`, `in_re` / `in_im`: signed 16-bit.
- `out_valid` / `out_ready`, `out_re` / `out_im`: signed 20-bit Q16.4 bins in
  natural order, with `out_first` / `out_last`.
- `cfg_we`, `cfg_addr[5:0]`, `cfg_wdata[15:0]`, `cfg_rdata[15:0]`:

| Address | Write | Read |
|---|---|---|
| 0 to 31 | shadow coefficient `h[address]`, signed Q1.15 | zero |
| 32 | bit 0 = 1 commits the shadow bank | bit 0 = `pending` |
| 33 to 63 | ignored | zero |

Writes and commits while `pending` is set are ignored. See "Coefficient update"
in [the specification](../spec/target-spec.md#coefficient-update).

## Timing behaviour

The chain is lock-step on accepted input samples and has no flush. `in_ready`
depends combinationally on `out_ready`, and `out_valid` on `in_valid`, as in
the upstream wrapper. Unstalled, it takes one sample per clock and bin 0 of
frame 0 transfers on the edge accepting sample 538: the FFT's 532 plus 6 FIR
registers (history, products, three adder levels, rounding). No timing closure
is claimed.
