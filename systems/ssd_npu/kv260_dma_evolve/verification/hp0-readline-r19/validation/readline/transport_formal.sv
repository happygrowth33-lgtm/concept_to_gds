module transport_formal(input clk);
    (* anyseq *) reg reset,mem_valid,mem_write,rsp_ready,line_flush,line_allowed;
    (* anyseq *) reg [31:0] mem_addr;
    (* anyseq *) reg [127:0] mem_wdata,m_axi_rdata;
    (* anyseq *) reg m_axi_arready,m_axi_rvalid,m_axi_rlast,m_axi_awready,m_axi_wready,m_axi_bvalid;
    (* anyseq *) reg [1:0] m_axi_rresp,m_axi_bresp;
    wire mem_ready,rsp_valid,rsp_error;
    wire [127:0] rsp_data,m_axi_wdata;
    wire m_axi_arvalid,m_axi_rready,m_axi_awvalid,m_axi_wvalid,m_axi_bready,m_axi_wlast;
    wire [31:0] m_axi_araddr,m_axi_awaddr;
    wire [7:0] m_axi_arlen,m_axi_awlen;
    wire [2:0] m_axi_arsize,m_axi_awsize;
    wire [1:0] m_axi_arburst,m_axi_awburst;
    wire [15:0] m_axi_wstrb;
    gemma_tensor_axi #(.READ_LINES(1)) dut(.*);
    wire launch=mem_valid && mem_ready;
    reg past=0, pending, write_kind, may_fill;
    reg [31:0] address;
    reg [127:0] write_payload;
    reg saw_fill, saw_hit;
    `ifdef COHERENCE
    // Track one arbitrary beat/bit. Unfold any requested return into its
    // physical beat, comparing against the most recent local or host write.
    wire [27:0] watch=28'h124;
    // Four different tags compete for two entries. Choose one watched address;
    // state/data stalls and arbitrary 32-bit tags are covered in the bmc task.
    always @* begin
        assume(mem_addr[31:10]==22'h4 && mem_addr[3:0]==0);
        assume(m_axi_arready && m_axi_awready && m_axi_wready && rsp_ready);
        assume(m_axi_rvalid && m_axi_bvalid);
    end
    (* anyseq *) reg host_write, host_value;
    reg shadow, demanded, reference_bit;
    reg [27:0] physical;
    reg [7:0] remaining;
    always @(posedge clk) begin
        if (reset) demanded<=0;
        else begin
            assume(m_axi_rresp==0 && m_axi_bresp==0);
            if (host_write) begin
                assume(line_flush && mem_ready && !mem_valid);
                shadow<=host_value;
            end
            if (launch) begin
                demanded<=!mem_write && mem_addr=={watch,4'h0};
                reference_bit<=shadow;
                if (mem_write && mem_addr=={watch,4'h0}) shadow<=mem_wdata[0];
            end
            if (m_axi_arvalid && m_axi_arready) begin
                physical<=m_axi_araddr[31:4];
                remaining<=m_axi_arlen;
            end
            if (m_axi_rvalid && m_axi_rready) begin
                assume(m_axi_rlast==(remaining==0));
                if (physical==watch) assume(m_axi_rdata[0]==shadow);
                physical<=physical+1'b1;
                remaining<=remaining-1'b1;
            end
            if (rsp_valid && demanded) assert(!rsp_error && rsp_data[0]==reference_bit);
        end
    end
    `endif
    `ifdef COVER_TRACE
    // Exercise a full fill followed by a second demand on its neighboring beat.
    // These stimulus constraints apply only to the reachability witness.
    reg [5:0] step=0;
    always @* begin
        assume(reset==(step==0)); assume(line_allowed); assume(!line_flush);
        assume(!mem_write); assume(mem_valid); assume(rsp_ready); assume(m_axi_arready);
        assume(m_axi_rvalid); assume(m_axi_rdata==0); assume(mem_wdata==0); assume(m_axi_rresp==0); assume(m_axi_rlast==(step==18));
        assume(mem_addr==(step<20 ? 32'h1200 : 32'h1210));
    end
    always @(posedge clk) begin
        step<=step+1'b1;
        if(reset) saw_fill<=0;
        else if(m_axi_arvalid && m_axi_arready && m_axi_arlen==15) saw_fill<=1;
        cover(step==21 && saw_fill && rsp_valid && !rsp_error);
    end
    `endif
    `ifndef COHERENCE
    `ifndef COVER_TRACE
    always @(posedge clk) begin
        past<=1;
        if (!past) assume(reset);
        if (reset) begin
            pending<=0; saw_fill<=0; saw_hit<=0;
            assert(!mem_ready && !rsp_valid && !m_axi_arvalid && !m_axi_awvalid &&
                   !m_axi_wvalid && !m_axi_rready && !m_axi_bready);
        end else begin
            if (launch) begin
                assert(!pending);
                pending<=1; address<=mem_addr; write_payload<=mem_wdata; write_kind<=mem_write;
                may_fill<=line_allowed && !line_flush;
            end
            if (rsp_valid) begin
                assert(pending);
                if(rsp_ready) pending<=0;
            end
            if (m_axi_arvalid) begin
                assert(pending && !write_kind && address[3:0]==0);
                assert(m_axi_arsize==4 && m_axi_arburst==1);
                if (m_axi_arlen==15) begin
                    assert(may_fill && m_axi_araddr=={address[31:8],8'd0});
                    assert({1'b0,m_axi_araddr[11:0]}+13'd256<=13'd4096);
                    if (m_axi_arready) saw_fill<=1;
                end else assert(m_axi_arlen==0 && m_axi_araddr==address);
            end
            if(m_axi_awvalid || m_axi_wvalid) begin
                assert(pending && write_kind && address[3:0]==0);
                assert(m_axi_awlen==0 && m_axi_awburst==1 && m_axi_awsize==4);
                assert(m_axi_awaddr==address && m_axi_wdata==write_payload && m_axi_wlast && (&m_axi_wstrb));
            end
            if(past && !$past(reset)) begin
                if($past(m_axi_arvalid && !m_axi_arready))
                    assert(m_axi_arvalid && $stable({m_axi_araddr,m_axi_arlen}));
                if($past(m_axi_wvalid && !m_axi_wready))
                    assert(m_axi_wvalid && $stable({m_axi_wdata,m_axi_wstrb}));
                if($past(m_axi_awvalid && !m_axi_awready))
                    assert(m_axi_awvalid && $stable(m_axi_awaddr));
                if($past(rsp_valid && !rsp_ready))
                    assert(rsp_valid && $stable({rsp_error,rsp_data}));
                if($past(launch && mem_addr[3:0]!=0)) assert(rsp_valid && rsp_error);
                if($past(launch && !mem_write && mem_addr[3:0]==0 && line_flush))
                    assert(m_axi_arvalid && m_axi_arlen==0);
                if ($past(launch && !mem_write && mem_addr[3:0]==0) && rsp_valid) begin
                    assert(saw_fill && !rsp_error);
                    saw_hit<=1;
                end
            end

        end
    end
    `endif
    `else
    always @(posedge clk) begin
        past<=1;
        if (!past) assume(reset);
    end
    `endif
endmodule
