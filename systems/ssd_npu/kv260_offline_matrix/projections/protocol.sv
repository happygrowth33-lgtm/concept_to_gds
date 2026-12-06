module protocol(input clk, resetn, start, s_valid, input [31:0] rows,row_base, input [127:0] s_data);
    wire s_ready,busy,done,m_valid;
    wire [31:0] rows_done,beats_in,m_index;
    wire [1:0] flags;
    wire signed [63:0] m_value;
    reg history=0;
`ifdef EXPOSE_STATE
    wire [1:0] state;
    // The induction proof observes the actual controller state via Yosys expose.
    // prove busy tracks the encoded state from reset to strengthen induction.
    always @(posedge clk) if (history) assert(busy==(state!=0));
`endif
    projections dut(.*);

    always @(posedge clk) begin
        history<=1;
        if (!history) assume(!resetn);
        if (history) begin
            if (!$past(resetn)) begin
                assert(!busy && !done && !m_valid && !rows_done && !beats_in);
            end else if ($past(!busy && start)) begin
                assert(busy && !done && !rows_done && !beats_in);
            end else begin
                assert(rows_done==$past(rows_done)+$past(m_valid));
                assert(beats_in==$past(beats_in)+$past(s_valid && s_ready));
            end
            if ($past(resetn)) begin
                assert(!done || !busy);
                if ($past(done)) assert(!done);
            end
        end
    end
endmodule
