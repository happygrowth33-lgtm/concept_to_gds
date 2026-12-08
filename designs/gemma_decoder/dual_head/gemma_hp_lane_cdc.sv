`default_nettype none
module gemma_hp_lane_cdc #(parameter HAS_SLOW=1)(
    input wire clk,resetn,head_clk,head_resetn,head_owner,
    // Bundles are AXI payloads; VALID/READY remain separate on every channel.
    input wire [44:0] s_ar,s_aw, input wire [144:0] s_w,
    input wire s_arv,s_awv,s_wv,s_rr,s_br,
    output wire s_arr,s_awr,s_wr,s_rv,s_bv,output wire [130:0] s_r,output wire [1:0] s_b,
    input wire [44:0] h_ar,h_aw, input wire [144:0] h_w,
    input wire h_arv,h_awv,h_wv,h_rr,h_br,
    output wire h_arr,h_awr,h_wr,h_rv,h_bv,output wire [130:0] h_r,output wire [1:0] h_b,
    output wire [44:0] ar,aw,output wire [144:0] w,output wire arv,awv,wv,rr,br,
    input wire arr,awr,wr,rv,bv,input wire [130:0] r,input wire [1:0] b);
    wire [44:0] slow_ar,slow_aw;
    wire [144:0] slow_w;
    wire slow_arv,slow_awv,slow_wv,slow_rr,slow_br;
    if (HAS_SLOW) begin : crossing
        (* KEEP_HIERARCHY="yes" *) gemma_clock_fifo #(45) ar_fifo(clk,resetn,s_arv,s_arr,s_ar,head_clk,head_resetn,slow_arv,!head_owner && arr,slow_ar);
        (* KEEP_HIERARCHY="yes" *) gemma_clock_fifo #(45) aw_fifo(clk,resetn,s_awv,s_awr,s_aw,head_clk,head_resetn,slow_awv,!head_owner && awr,slow_aw);
        (* KEEP_HIERARCHY="yes" *) gemma_clock_fifo #(145) w_fifo(clk,resetn,s_wv,s_wr,s_w,head_clk,head_resetn,slow_wv,!head_owner && wr,slow_w);
        (* KEEP_HIERARCHY="yes" *) gemma_clock_fifo #(131) r_fifo(head_clk,head_resetn,!head_owner && rv,slow_rr,r,clk,resetn,s_rv,s_rr,s_r);
        (* KEEP_HIERARCHY="yes" *) gemma_clock_fifo #(2) b_fifo(head_clk,head_resetn,!head_owner && bv,slow_br,b,clk,resetn,s_bv,s_br,s_b);
    end else begin : no_slow_master
        assign {slow_ar,slow_aw,slow_w,slow_arv,slow_awv,slow_wv,slow_rr,slow_br}='0;
        assign {s_arr,s_awr,s_wr,s_rv,s_bv,s_r,s_b}='0;
    end
    assign {ar,aw,w,arv,awv,wv,rr,br}=head_owner ?
        {h_ar,h_aw,h_w,h_arv,h_awv,h_wv,h_rr,h_br} :
        {slow_ar,slow_aw,slow_w,slow_arv,slow_awv,slow_wv,slow_rr,slow_br};
    assign {h_arr,h_awr,h_wr,h_rv,h_bv}=head_owner ? {arr,awr,wr,rv,bv} : 5'b0;
    assign h_r=r;
    assign h_b=b;
endmodule
`default_nettype wire
