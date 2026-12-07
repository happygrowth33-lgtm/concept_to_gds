`timescale 1ns/1ps
module gemma_decoder_system_tb;
    localparam [223:0] BASES={
        32'h40000000,32'h38000000,32'h30000000,32'h20000000,
        32'h10000000,32'h09000000,32'h01000000
    };
    reg clk=0,resetn=0;
    always #5 clk=!clk;
    reg begin_valid=0, token_valid=0, token_gather=0;
    wire begin_ready, token_ready;
    reg [223:0] begin_bases=BASES;
    reg [15:0] begin_epoch=0, token_epoch=0, token_position=0;
    reg [31:0] token_id=0;

    wire local_memory_idle;
    wire cmd_valid;
    reg cmd_ready=0;
    wire [15:0] cmd_epoch,cmd_position;
    wire [9:0] cmd_index;
    wire [17:0] cmd_token_id;
    wire [7:0] cmd_op,cmd_layer,cmd_head;
    wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst;
    wire [31:0] cmd_read_bytes,cmd_write_bytes;
    wire [15:0] cmd_first_key,cmd_visible_keys;

    reg external_retire_valid=0,external_retire_quiescent=0,external_retire_fault=0;
    wire external_retire_ready;
    reg [15:0] external_retire_epoch=0,external_retire_position=0;
    reg [9:0] external_retire_index=0;
    reg [31:0] external_retire_read_bytes=0,external_retire_write_bytes=0,external_retire_token_id=0;
    wire result_valid,result_is_begin,result_has_token;
    reg result_ready=0;
    wire [1:0] result_status;
    wire [31:0] result_token_id,issued_commands,retired_commands,stale_completions;


    wire m_axi_arvalid,m_axi_rready,m_axi_awvalid,m_axi_wvalid,m_axi_bready;
    wire [31:0] m_axi_araddr,m_axi_awaddr;
    wire [7:0] m_axi_arlen,m_axi_awlen;
    wire [2:0] m_axi_arsize,m_axi_awsize;
    wire [1:0] m_axi_arburst,m_axi_awburst;
    wire [127:0] m_axi_wdata;
    wire [15:0] m_axi_wstrb;
    wire m_axi_wlast;
    reg m_axi_rvalid=0, m_axi_rlast=1, m_axi_bvalid=0;
    reg [127:0] m_axi_rdata;
    reg [1:0] m_axi_rresp=0,m_axi_bresp=0;
    reg [31:0] source;
    localparam [31:0] NORM=32'h20002000, RESIDUAL=32'h20000000, Q8=32'h20003000;
    reg [31:0] gamma_base[0:0];
    reg [127:0] embedding[0:42], oracle[0:522], gamma[0:159];
    reg [127:0] observed_norm[0:159], observed_residual[0:159];
    integer cycle=0, reads=0,writes=0, embed_reads=0,gamma_reads=0,scratch_reads=0;
    reg aw_pending=0,w_pending=0;
    reg [31:0] saved_aw;
    reg [127:0] saved_w;
    wire m_axi_arready = !m_axi_rvalid && cycle%3!=0;
    wire m_axi_awready = !aw_pending && !m_axi_bvalid && cycle%5!=1;
    wire m_axi_wready = !w_pending && !m_axi_bvalid && cycle%7!=2;
    gemma_decoder_system dut(.*);

    always @(posedge clk) if(resetn) begin
        cycle<=cycle+1;
        if (m_axi_rvalid && m_axi_rready) m_axi_rvalid<=0;
        if (m_axi_arvalid && m_axi_arready) begin
            if (m_axi_arsize!==4 || m_axi_arlen!==0 || m_axi_arburst!==1)
                $fatal(1,"wrong native op read geometry");
            if (embed_reads<43) begin
                if (m_axi_araddr!==source+16*embed_reads) $fatal(1,"embedding read outside row");
                m_axi_rdata<=embedding[embed_reads]; embed_reads<=embed_reads+1;
            end else if (writes<320) begin
                if (scratch_reads>=160 || m_axi_araddr!==NORM+16*scratch_reads)
                    $fatal(1,"embed-scale did not read staged embedding");
                m_axi_rdata<=observed_norm[scratch_reads]; scratch_reads<=scratch_reads+1;
            end else if (m_axi_araddr==gamma_base[0]+16*gamma_reads && gamma_reads<160)
                begin m_axi_rdata<=gamma[gamma_reads]; gamma_reads<=gamma_reads+1; end
            else if (scratch_reads>=320) begin
                if (scratch_reads>=480 || m_axi_araddr!==NORM+16*(scratch_reads-320))
                    $fatal(1,"quantization did not read real norm output");
                m_axi_rdata<=observed_norm[scratch_reads-320]; scratch_reads<=scratch_reads+1;
            end else begin
                if (scratch_reads>=320 || m_axi_araddr!==RESIDUAL+16*(scratch_reads-160))
                    $fatal(1,"RMS read outside scaled residual");
                m_axi_rdata<=observed_residual[scratch_reads-160]; scratch_reads<=scratch_reads+1;
            end
            m_axi_rvalid<=1; reads<=reads+1;
        end
        if (m_axi_awvalid && m_axi_awready) begin
            if(m_axi_awsize!==4 || m_axi_awlen!==0 || m_axi_awburst!==1)
                $fatal(1,"wrong embedding destination geometry");
            aw_pending<=1; saved_aw<=m_axi_awaddr;
        end
        if (m_axi_wvalid && m_axi_wready) begin
            if(!m_axi_wlast || m_axi_wstrb!==16'hffff) $fatal(1,"bad embedding write framing");
            w_pending<=1; saved_w<=m_axi_wdata;
        end
        if(m_axi_bvalid && m_axi_bready) m_axi_bvalid<=0;
        if(aw_pending && w_pending && cycle%5!=3) begin
            if (writes<160) begin
                if(saved_aw!==NORM+16*writes) $fatal(1,"bad embedding write address");
                observed_norm[writes]<=saved_w;
            end else if (writes<320) begin
                if(saved_aw!==RESIDUAL+16*(writes-160)) $fatal(1,"bad scaled write address");
                observed_residual[writes-160]<=saved_w;
            end else begin
                if(writes<480) begin
                    if(saved_aw!==NORM+16*(writes-320)) $fatal(1,"bad norm write address");
                    observed_norm[writes-320]<=saved_w;
                end else if(writes>=523 || saved_aw!==Q8+16*(writes-480))
                    $fatal(1,"bad quantized row write address");
            end
            if(saved_w!==oracle[writes])
                $fatal(1,"GGUF chain FP32 mismatch at output beat %d expected %h got %h",writes,oracle[writes],saved_w);
            aw_pending<=0;w_pending<=0;m_axi_bvalid<=1;writes<=writes+1;
        end
    end

    task automatic init(input [15:0] e,input [223:0] bases);
        begin
            @(negedge clk); begin_valid=1; begin_epoch=e; begin_bases=bases;
            @(posedge clk); if (!begin_ready) $fatal(1,"begin stalled");
            @(negedge clk); begin_valid=0;
        end
    endtask

    task automatic token(input [15:0] e,p,input [31:0] i,input bit gather);
        begin
            @(negedge clk);
            token_valid=1; token_epoch=e; token_position=p; token_id=i; token_gather=gather;
            @(posedge clk); if (!token_ready) $fatal(1,"token command stalled");
            @(negedge clk); token_valid=0;
        end
    endtask

    task automatic response(input [1:0] status,input bit from_begin,gather,input [31:0] id);
        begin
            wait(result_valid);
            repeat (3) begin
                @(negedge clk);
                if (!result_valid || result_status!==status || result_is_begin!==from_begin ||
                    result_has_token!==gather || result_token_id!==id || cmd_valid)
                    $fatal(1,"unexpected or unstable command result");
            end
            result_ready=1;
            @(negedge clk); result_ready=0;
        end
    endtask

    integer i;
    integer selected;
    initial begin
        $readmemh("gamma.hex",gamma);
        $readmemh("gamma-addr.hex",gamma_base);
        repeat(4) @(negedge clk); resetn=1;
        for(i=0;i<2;i=i+1) begin
            @(negedge clk); reads=0; writes=0; embed_reads=0; scratch_reads=0; gamma_reads=0;
            selected=i==0 ? 2 : 9079;
            source=32'h10000000 + ((selected*680) & ~15);
            $readmemh($sformatf("embedding-%0d.hex",i),embedding);
            $readmemh($sformatf("fp32-%0d.hex",i),oracle,0,159);
            $readmemh($sformatf("scaled-%0d.hex",i),oracle,160,319);
            $readmemh($sformatf("normalized-%0d.hex",i),oracle,320,479);
            $readmemh($sformatf("packed-%0d.hex",i),oracle,480,522);
            init(3+i,BASES);
            response(0,1,0,0);
            if(reads || writes || cmd_valid) $fatal(1,"cache BEGIN touched DDR");
            token(3+i,0,selected,0);
            do @(negedge clk); while (!cmd_valid);
            if(reads!==683 || writes!==523 || (cmd_op!==6 && cmd_op!==16) || cmd_src0!==Q8 ||
               cmd_index!==5 || cmd_token_id!==selected)
                $fatal(1,"numeric and DDR effects not retired before projection %d %d op=%d pc=%d",reads,writes,cmd_op,cmd_index);
            $display("PASS exact embedding/norm/Q8 chain token=%0d DDR reads=%0d exact FP32 words=1920 packed bytes=688",selected,reads);
            cmd_ready=1;
            @(negedge clk); cmd_ready=0;
            external_retire_epoch=cmd_epoch; external_retire_index=cmd_index;
            external_retire_position=cmd_position;
            external_retire_quiescent=1; external_retire_fault=1; external_retire_valid=1;
            @(negedge clk); external_retire_valid=0;
            response(2,0,0,0);
            if(cmd_valid) $fatal(1,"faulty vector command advanced");
        end
        $display("PASS resident AXI embedding, scale, RMS and target-native Q8 packing on even/odd real Gemma rows");
        $finish;
    end
    initial begin repeat(40000) @(posedge clk); $fatal(1,"decoder embedding deadline"); end
endmodule
