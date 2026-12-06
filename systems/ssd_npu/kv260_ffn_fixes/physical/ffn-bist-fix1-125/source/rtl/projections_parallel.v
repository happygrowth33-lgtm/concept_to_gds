// All lanes share one launch. Each has an independent 128-bit input stream
// and always-ready result sink. The caller sets global contiguous row ranges.
module projections_parallel #(parameter LANES = 2) (
    input wire clk, resetn, start,
    input wire [LANES*32-1:0] lane_rows, lane_base,
    input wire [LANES-1:0] s_valid,
    output wire [LANES-1:0] s_ready,
    input wire [LANES*128-1:0] s_data,
    output wire [LANES-1:0] m_valid,
    output wire [LANES*32-1:0] m_index,
    output wire [LANES*64-1:0] m_value,
    output wire [LANES*2-1:0] flags,
    output wire [LANES*32-1:0] rows_done, beats_in,
    output reg busy,
    output wire done
);
    wire [LANES-1:0] lane_done;
    reg [LANES-1:0] completed;
    wire launch = start && !busy;
    // Include new completions in the reduction so a synchronous consumer sees
    // group completion on the final lane's done cycle.
    assign done = busy && (&(completed | lane_done));
    always @(posedge clk) begin
        if (!resetn) begin
            busy <= 0;
            completed <= 0;
        end else if (launch) begin
            busy <= 1;
            completed <= 0;
        end else if (busy) begin
            completed <= completed | lane_done;
            if (done)
                busy <= 0;
        end
    end
    genvar i;
    generate for(i=0; i<LANES; i=i+1) begin : engine
        projections tile(.clk(clk),.resetn(resetn),.start(launch),
            .rows(lane_rows[32*i+:32]),.row_base(lane_base[32*i+:32]),
            .s_valid(s_valid[i]),.s_ready(s_ready[i]),.s_data(s_data[128*i+:128]),
            .m_valid(m_valid[i]),.m_index(m_index[32*i+:32]),.m_value(m_value[64*i+:64]),
            .flags(flags[2*i+:2]),.rows_done(rows_done[32*i+:32]),
            .beats_in(beats_in[32*i+:32]),.busy(),.done(lane_done[i]));
    end endgenerate
endmodule
