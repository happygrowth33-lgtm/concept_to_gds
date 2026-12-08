`timescale 1ns/1ps
module independent_tb;
    reg clk=0, reset=1, wr_valid=0, drain=0, error_clear=0;
    reg [31:0] wr_addr=0;
    reg [127:0] wr_data=0;
    reg [15:0] wr_strb=0;
    reg [23:0] probe_tag=0;
    reg m_axi_awready=0, m_axi_wready=0, m_axi_bvalid=0;
    reg [1:0] m_axi_bresp=0;
    wire wr_ready, empty, probe_block, error;
    wire m_axi_awvalid, m_axi_wvalid, m_axi_wlast, m_axi_bready;
    wire [31:0] m_axi_awaddr;
    wire [7:0] m_axi_awlen;
    wire [127:0] m_axi_wdata;
    wire [15:0] m_axi_wstrb;
    gemma_write_coalescer2 dut(.*);

    task tick;
        begin #2; clk=1; #2; clk=0; #2; end
    endtask
    task check(input bit pass, input string reason);
        if (!pass) $fatal(1,"%s",reason);
    endtask

    reg [31:0] addr_log[0:99];
    reg [127:0] data_log[0:99], received[0:15];
    reg [15:0] strb_log[0:99], strobes[0:15];
    reg [7:0] expected[0:8191], actual[0:8191];
    integer inputs=0, committed=0, bursts=0, w_first=0, aw_first=0, together=0;
    integer zero=0, partial=0, per_byte[0:15];
    function [127:0] payload(input integer serial);
        integer k;
        for(k=0;k<16;k=k+1) payload[8*k+:8]=8'h4b + 13*serial + 19*k;
    endfunction
    task accept(input [31:0] a, input [15:0] mask);
        integer j;
        begin
            wr_valid=1; wr_addr=a; wr_data=payload(inputs); wr_strb=mask; #1;
            check(wr_ready === 1'b1,"expected local acceptance");
            addr_log[inputs]=a; data_log[inputs]=wr_data; strb_log[inputs]=mask;
            for(j=0;j<16;j=j+1) if(mask[j]) begin
                expected[a[12:0]+j]=wr_data[8*j+:8];
                per_byte[j]=per_byte[j]+1;
            end
            if (!mask) zero=zero+1;
            if (mask!=0 && mask!=16'hffff) partial=partial+1;
            inputs=inputs+1; tick; wr_valid=0;
        end
    endtask
    task start_send;
        begin drain=1; #1; check(empty===1'b0,"premature empty before drain"); tick; end
    endtask
    task probe(input [23:0] tag_value, input bit want);
        begin probe_tag=tag_value; #1; check(probe_block===want,"unexpected read probe hazard"); end
    endtask

    // Explicit address and beat count are from the stimulus, independent of the DUT's state.
    // policy 0 accepts AW before any W; 1 accepts all W before AW; 2 interleaves;
    // 3 accepts first W and AW together with AWREADY following WVALID.
    task consume(input [31:0] base, input integer count, input integer policy,
                 input integer b_delay, input [1:0] resp, input bit clear_on_b);
        integer cycles, n, j, k, first_w_cycle, aw_cycle;
        reg got_aw;
        reg [31:0] observed_base;
        begin
            cycles=0; n=0; got_aw=0; first_w_cycle=-1; aw_cycle=-1;
            while(!got_aw || n!=count) begin
                case(policy)
                0: begin m_axi_awready=(cycles>=4); m_axi_wready=got_aw && (cycles%3!=0); end
                1: begin m_axi_awready=n==count && cycles%3==2; m_axi_wready=cycles%4==2; end
                2: begin m_axi_awready=cycles%9==7; m_axi_wready=(cycles%5==2 || cycles%5==4); end
                3: begin m_axi_awready=m_axi_wvalid; m_axi_wready=1; end
                endcase
                #1;
                check(m_axi_awvalid===!got_aw && m_axi_wvalid===(n<count),"independent VALID future or stall");
                check(!m_axi_bready && !empty,"B/empty before address and final W");
                probe(24'habcdef,1);
                if(!got_aw) begin
                    check(m_axi_awaddr===base && m_axi_awlen===(count-1),"AW address or length");
                    check(({1'b0,m_axi_awaddr[11:0]} + count*16)<=4096,"burst crosses 4KiB");
                    if(m_axi_awready) begin got_aw=1; aw_cycle=cycles; observed_base=m_axi_awaddr; end
                end
                if(n<count) begin
                    check(addr_log[committed+n]===base+16*n,"expected accepted-order addresses");
                    check(m_axi_wdata===data_log[committed+n] && m_axi_wstrb===strb_log[committed+n],
                          "W payload or partial/zero strobe lost");
                    check(m_axi_wlast===(n==count-1),"bad WLAST");
                    if(m_axi_wready) begin
                        if(n==0) first_w_cycle=cycles;
                        received[n]=m_axi_wdata; strobes[n]=m_axi_wstrb; n=n+1;
                    end
                end
                tick; cycles=cycles+1; check(cycles<120,"burst timeout");
            end
            if(first_w_cycle<aw_cycle) w_first=w_first+1;
            if(first_w_cycle>aw_cycle) aw_first=aw_first+1;
            if(first_w_cycle==aw_cycle) together=together+1;
            m_axi_awready=0; m_axi_wready=0;
            for(k=0;k<b_delay;k=k+1) begin
                #1; check(m_axi_bready && !m_axi_wvalid && !m_axi_awvalid && !empty && !wr_ready,"delayed B state");
                tick;
            end
            // This legal subordinate updates strobed bytes even for a later error response.
            for(k=0;k<count;k=k+1)
                for(j=0;j<16;j=j+1)
                    if(strobes[k][j]) actual[observed_base[12:0]+16*k+j]=received[k][8*j+:8];
            m_axi_bvalid=1; m_axi_bresp=resp; error_clear=clear_on_b; #1;
            check(m_axi_bready===1'b1,"response handshake");
            tick; m_axi_bvalid=0; error_clear=0;
            if(resp!=0) check(error===1'b1,"failed B lost or masked by concurrent clear");
            check(empty===1'b1,"empty after B");
            drain=0; committed=committed+count; bursts=bursts+1;
        end
    endtask

    integer i;
    initial begin
        for(i=0;i<8192;i=i+1) begin expected[i]=((i*7)^33); actual[i]=expected[i]; end
        for(i=0;i<16;i=i+1) per_byte[i]=0;
        tick; reset=0; #1; check(empty && !error,"initial reset");
        // Page-end partial and zero strobes; hold the legal following write through backpressure.
        accept('h0fd0,16'h8001); accept('h0fe0,16'h0000); accept('h0ff0,16'h00f0);
        wr_valid=1; wr_addr='h1000; wr_data=payload(inputs); wr_strb=16'h8421; #1;
        check(wr_ready===1'b0,"page boundary must split");
        tick; consume('h0fd0,3,1,13,0,0);
        accept('h1000,16'h8421); accept('h1010,16'h00ff);
        start_send; consume('h1000,2,0,7,2,1);
        repeat(3) tick; check(error===1'b1,"error cleared without request");
        error_clear=1; tick; error_clear=0; check(error===1'b0,"clear ignored");
        // A run straddling a 256-byte line probes both touched lines, one byte per beat.
        for(i=0;i<16;i=i+1) accept('h02f0+16*i,16'b1<<i);
        probe(24'h2,1); probe(24'h3,1); probe(24'h1,0); probe(24'h4,0);
        tick; consume('h02f0,16,2,17,0,0);
        // Drain is a request. Continued local acceptance has priority during fill.
        accept('h1020,16'h5aa5); drain=1; accept('h1030,16'ha55a); tick;
        consume('h1020,2,3,2,0,0);
        // Two rewrites to the identical byte address must issue as distinct bursts, in order.
        accept('h1030,16'hff00);
        wr_valid=1; wr_addr='h1030; wr_data=payload(inputs); wr_strb=16'h0101; #1;
        check(wr_ready===1'b0,"same address write improperly appended");
        tick; consume('h1030,1,0,3,0,0);
        accept('h1030,16'h0101); start_send; consume('h1030,1,1,1,0,0);
        for(i=0;i<8192;i=i+1) check(actual[i]===expected[i],"final byte shadow mismatch");
        for(i=0;i<16;i=i+1) check(per_byte[i]>0,"byte lane never updated");
        check(committed==inputs && zero==1 && w_first>0 && aw_first>0 && together>0,"coverage totals");
        $display("PASS functional accepted=%0d bursts=%0d w_first=%0d aw_first=%0d simultaneous=%0d zero=%0d partial=%0d checked_bytes=8192",inputs,bursts,w_first,aw_first,together,zero,partial);

        // A local caller that waits for its only write before producing another cannot induce issue.
        accept('h1130,16'hff03);
        probe(24'h11,1); probe(24'h12,0);
        repeat(48) begin
            check(!empty && !m_axi_awvalid && !m_axi_wvalid && !m_axi_bready,"lone write issued without trigger");
            tick;
        end
        // The caller sees a conflicting read, stops ingress, and explicitly flushes by draining through B.
        probe(24'h11,1); start_send; consume('h1130,1,0,13,0,0); probe(24'h11,0);
        for(i=0;i<8192;i=i+1) check(actual[i]===expected[i],"read after conflicting drain observed stale data");
        wr_addr='h1131; wr_valid=1;
        repeat(3) begin #1; check(!wr_ready && empty,"unaligned write was consumed"); tick; end
        wr_valid=0;
        $display("PASS lone write held 48 clocks until conflict drain, 13-cycle B delay, read shadow current; unaligned ingress refused");

        // Mid-transaction reset aborts local state. Subordinate is jointly reset with it.
        accept('h1ff0,16'hffff); start_send; m_axi_wready=1; #1;
        check(m_axi_wvalid && m_axi_awvalid && m_axi_wlast,"could not arrange orphan W before AW");
        tick; m_axi_wready=0; #1; check(m_axi_awvalid && !m_axi_wvalid && !m_axi_bready,"waiting for late AW");
        reset=1; #1; check(!wr_ready && !m_axi_awvalid && !m_axi_wvalid && !m_axi_bready,"handshake while reset");
        tick; tick; reset=0; #1; check(empty && !error && !m_axi_awvalid && !m_axi_wvalid,"abort did not clear state");
        // Local abort consumed the pending entry. The jointly reset subordinate discards its unmatched W.
        committed=inputs;
        accept('h0400,16'hffff); start_send; consume('h0400,1,3,3,0,0);
        $display("PASS coordinated reset after W-before-AW discards pending run and fresh singleton completes");
        $finish;
    end
endmodule
