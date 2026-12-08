// Both sides of this mux are in head_clk. The slow port's FIFO input/output
// handshakes are the only memory-side connections in the system clock domain.
for (port=0;port<4;port=port+1) begin : dual_hp
    wire [44:0] s_ar,s_aw;
    wire [144:0] s_w;
    wire s_arv,s_awv,s_wv,s_rr,s_br,s_arr,s_awr,s_wr,s_rv,s_bv;
    wire [130:0] s_r;
    wire [1:0] s_b;
    if (port==0) begin : local_master
        assign s_ar={local_araddr,local_arlen,local_arsize,local_arburst};
        assign s_aw={local_awaddr,local_awlen,local_awsize,local_awburst};
        assign s_w={local_wdata,local_wstrb,local_wlast};
        assign {s_arv,s_awv,s_wv,s_rr,s_br}={local_arvalid,local_awvalid,local_wvalid,local_rready,local_bready};
        assign {local_arready,local_awready,local_wready,local_rvalid,local_bvalid}={s_arr,s_awr,s_wr,s_rv,s_bv};
        assign {local_rdata,local_rresp,local_rlast}=s_r;
        assign local_bresp=s_b;
    end else if (port==2) begin : legacy_master
        assign s_ar={projection_araddr,projection_arlen,projection_arsize,projection_arburst};
        assign s_aw={projection_awaddr,projection_awlen,projection_awsize,projection_awburst};
        assign s_w={projection_wdata,projection_wstrb,projection_wlast};
        assign {s_arv,s_awv,s_wv,s_rr,s_br}={projection_arvalid,projection_awvalid,projection_wvalid,projection_rready,projection_bready};
        assign {projection_arready,projection_awready,projection_wready,projection_rvalid,projection_bvalid}={s_arr,s_awr,s_wr,s_rv,s_bv};
        assign {projection_rdata,projection_rresp,projection_rlast}=s_r;
        assign projection_bresp=s_b;
    end else begin
        assign {s_ar,s_aw,s_w,s_arv,s_awv,s_wv,s_rr,s_br}='0;
    end
    wire h_awr,h_wr,h_bv;
    wire [1:0] h_b;
    if (port==0) assign {head_awready,head_wready,head_bvalid,head_bresp}={h_awr,h_wr,h_bv,h_b};
    gemma_hp_lane_cdc #(.HAS_SLOW(port==0 || port==2)) fabric(
        .clk(clk),.resetn(sys_run),.head_clk(head_clk),.head_resetn(head_run),.head_owner(head_owner),
        .s_ar(s_ar),.s_aw(s_aw),.s_w(s_w),.s_arv(s_arv),.s_awv(s_awv),.s_wv(s_wv),.s_rr(s_rr),.s_br(s_br),
        .s_arr(s_arr),.s_awr(s_awr),.s_wr(s_wr),.s_rv(s_rv),.s_bv(s_bv),.s_r(s_r),.s_b(s_b),
        .h_ar({head_araddr[32*port+:32],head_arlen[8*port+:8],head_arsize[3*port+:3],head_arburst[2*port+:2]}),
        .h_aw({head_awaddr,head_awlen,head_awsize,head_awburst}),.h_w({head_wdata,head_wstrb,head_wlast}),
        .h_arv(head_arvalid[port]),.h_awv(port==0 && head_awvalid),.h_wv(port==0 && head_wvalid),
        .h_rr(head_rready[port]),.h_br(port==0 && head_bready),.h_arr(head_arready[port]),.h_awr(h_awr),.h_wr(h_wr),
        .h_rv(head_rvalid[port]),.h_bv(h_bv),.h_b(h_b),
        .h_r({head_rdata[128*port+:128],head_rresp[2*port+:2],head_rlast[port]}),
        .ar({m_axi_araddr[32*port+:32],m_axi_arlen[8*port+:8],m_axi_arsize[3*port+:3],m_axi_arburst[2*port+:2]}),
        .aw({m_axi_awaddr[32*port+:32],m_axi_awlen[8*port+:8],m_axi_awsize[3*port+:3],m_axi_awburst[2*port+:2]}),
        .w({m_axi_wdata[128*port+:128],m_axi_wstrb[16*port+:16],m_axi_wlast[port]}),
        .arv(m_axi_arvalid[port]),.awv(m_axi_awvalid[port]),.wv(m_axi_wvalid[port]),.rr(m_axi_rready[port]),.br(m_axi_bready[port]),
        .arr(m_axi_arready[port]),.awr(m_axi_awready[port]),.wr(m_axi_wready[port]),.rv(m_axi_rvalid[port]),.bv(m_axi_bvalid[port]),
        .r({m_axi_rdata[128*port+:128],m_axi_rresp[2*port+:2],m_axi_rlast[port]}),.b(m_axi_bresp[2*port+:2]));
end
