read_lef pdk/ihp-sg13g2/libs.ref/sg13g2_stdcell/lef/sg13g2_tech.lef
read_lef pdk/ihp-sg13g2/libs.ref/sg13g2_stdcell/lef/sg13g2_stdcell.lef
read_lef pdk/ihp-sg13g2/libs.ref/sg13g2_sram/lef/RM_IHPSG13_1P_256x48_c2_bm_bist.lef
read_verilog dsp_chain.v
link_design dsp_chain
initialize_floorplan -die_area {0 0 2681.28 2698.92} -core_area {10.08 11.34 2671.2 2687.58} -site CoreSite
place_macro -macro_name {u_fft/u_core/u_ro/g_bank\[0\].u_ram} -location {690.24 2555.28} -orientation R0 -exact
place_macro -macro_name {u_fft/u_core/u_ro/g_bank\[1\].u_ram} -location {1394.88 2555.28} -orientation R0 -exact
cut_rows -halo_width_x 12.0 -halo_width_y 12.0
write_def placed.def
