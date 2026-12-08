`timescale 1ps/1ps
module fifo_stress;
    bit s_clk,m_clk,s_resetn,m_resetn,s_valid,m_ready;
    wire s_ready,m_valid;wire [144:0] m_data;reg [144:0] s_data;
    int sw,mw,phase,seed;int unsigned offer,accept,wr_prng,rd_prng;
    int in_count=0,out_count=0;bit stalled=0;reg [144:0] held;
    initial begin
        if (!$value$plusargs("s=%d",sw) || !$value$plusargs("m=%d",mw) ||
            !$value$plusargs("phase=%d",phase) || !$value$plusargs("seed=%d",seed)) $fatal;
        wr_prng=seed;rd_prng=seed^32'hc0a51821;
    end
    initial begin #1;forever #(sw) s_clk=!s_clk;end
    initial begin #2;#(phase);forever #(mw) m_clk=!m_clk;end
    function automatic [31:0] mix(input [31:0] n);
        n=n^(n<<13);n=n^(n>>17);mix=n^(n<<5);
    endfunction
    function automatic [144:0] word(input [31:0] n);
        reg [159:0] v;
        for(int i=0;i<5;i++) begin n=mix(n+32'hac9431);v[32*i+:32]=n;end
        word=v[144:0];
    endfunction
    gemma_clock_fifo #(.WIDTH(145),.ADDR_BITS(3)) dut(.*);
    initial begin
        repeat(7) @(negedge s_clk);s_resetn=1;
        repeat(3) @(negedge m_clk);m_resetn=1;
    end
    always @(negedge s_clk) begin
        wr_prng=mix(wr_prng);
        if (!s_valid || accept) begin
            s_valid=s_resetn && in_count<10000 && wr_prng[2:0]!=0;
            s_data=word(in_count);
        end
    end
    always @(posedge s_clk) begin
        accept=s_valid && s_ready;
        if (accept) in_count=in_count+1;
    end
    always @(negedge m_clk) begin rd_prng=mix(rd_prng);m_ready=m_resetn && rd_prng[3:0]<7;end
    always @(posedge m_clk) begin
        if (stalled && (!m_valid || m_data!==held)) $fatal(1,"changed while stalled");
        stalled=m_valid && !m_ready;held=m_data;
        if (m_valid && m_ready) begin
            if (out_count>=in_count || m_data!==word(out_count)) $fatal(1,"word %0d",out_count);
            out_count=out_count+1;
            if (out_count==10000) begin
                if(in_count!=10000) $fatal;
                $display("PASS beats=%0d width=145 seed=%0d source_half_ps=%0d destination_half_ps=%0d phase_ps=%0d",
                          out_count,seed,sw,mw,phase);
                $finish;
            end
        end
    end
    initial begin #500000000; $fatal(1,"timeout");end
endmodule
