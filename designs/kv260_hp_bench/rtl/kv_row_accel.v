// KHC1 single-row adapter. Each row is 20 packed 64-byte Q8 block pairs.
module kv_row_accel (
    input  wire                clk,
    input  wire                resetn,
    input  wire                start,
    input  wire                stream_valid,
    output wire                stream_ready,
    input  wire [127:0]        stream_data,
    output reg  [5:0]          blocks,
    input  wire [6:0]          result_index,
    output wire signed [31:0]  result_data
);
    reg row_open;
    reg [1:0] quarter;
    reg [4:0] issued;
    reg [127:0] weight_lo, weight_hi, activation_lo;
    reg [127:0] results [0:19];

    wire enabled = row_open && resetn && !start;
    wire collecting = enabled && issued < 5'd20;
    wire core_ready, partial_valid;
    wire [127:0] partials;
    wire last_quarter = quarter == 2'd3;
    assign stream_ready = collecting && (!last_quarter || core_ready);
    wire core_valid = collecting && last_quarter && stream_valid;
    wire partial_ready = enabled && blocks < 6'd20;

    // On the fourth beat, the upstream ready/valid contract also holds the
    // activation high half stable if the compute pipeline is backpressured.
    kv_q8_block core (
        .clk(clk), .resetn(resetn && !start),
        .in_valid(core_valid), .in_ready(core_ready),
        .weights({weight_hi,weight_lo}), .activations({stream_data,activation_lo}),
        .out_valid(partial_valid), .out_ready(partial_ready), .partials(partials)
    );

    wire [4:0] lookup_block = result_index[6:2];
    wire [127:0] lookup = results[lookup_block];
    assign result_data = {1'b0,lookup_block} < blocks ?
                         lookup[result_index[1:0]*32 +: 32] : 32'sd0;

    always @(posedge clk) begin
        if (!resetn || start) begin
            row_open <= resetn && start;
            issued <= 0;
            blocks <= 0;
            quarter <= 0;
        end else begin
            if (stream_valid && stream_ready) begin
                case (quarter)
                    2'd0: weight_lo <= stream_data;
                    2'd1: weight_hi <= stream_data;
                    2'd2: activation_lo <= stream_data;
                    2'd3: issued <= issued + 1'b1;
                endcase
                quarter <= quarter + 1'b1;
            end
            if (partial_valid && partial_ready) begin
                results[blocks[4:0]] <= partials;
                blocks <= blocks + 1'b1;
            end
        end
    end
endmodule
