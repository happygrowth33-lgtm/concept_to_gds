module fifo_formal(input s_clk,m_clk,s_valid,m_ready,input [1:0] s_data);
    reg s_init=0,m_init=0;
    always @(posedge s_clk) s_init<=1;
    always @(posedge m_clk) m_init<=1;
    wire run=s_init && m_init;
    wire s_ready,m_valid;
    wire [1:0] m_data;
    gemma_clock_fifo #(.WIDTH(2),.ADDR_BITS(2)) dut(s_clk,run,s_valid,s_ready,s_data,m_clk,run,m_valid,m_ready,m_data);

    // Eight independent reference slots for a four-entry FIFO plus output.
    // Write and consume counters track only real ready/valid handshakes.
    reg [5:0] writes=0,reads=0;
    reg [1:0] expected[0:7];
    always @(posedge s_clk) if (run && s_valid && s_ready) begin
        expected[writes[2:0]]<=s_data;
        writes<=writes+1'b1;
    end
    reg hold=0;reg [1:0] prior;
    always @(posedge m_clk) begin
        if (hold) begin assert(m_valid);assert(m_data==prior);end
        hold<=run && m_valid && !m_ready;prior<=m_data;
        if (run && m_valid) begin
            assert(writes!=reads);
            assert(m_data==expected[reads[2:0]]);
            if (m_ready) reads<=reads+1'b1;
        end
    end
    always @(*) if (run) begin
        assert(writes-reads<=6'd5);
        cover(reads>=5 && writes>=7);
    end
endmodule
