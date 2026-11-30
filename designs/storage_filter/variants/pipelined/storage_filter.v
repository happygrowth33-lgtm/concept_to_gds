module storage_filter (
    input wire clk, reset,
    input wire in_valid,
    output wire in_ready,
    input wire [63:0] in_query, in_vector,
    input wire [15:0] in_id,
    input wire [10:0] in_threshold,
    output wire out_valid,
    input wire out_ready,
    output reg [15:0] out_id,
    output reg [10:0] out_distance
);
    wire [7:0] magnitude [0:7];
    genvar lane;
    generate for (lane = 0; lane < 8; lane = lane + 1) begin : distance_lane
        wire signed [7:0] query = in_query[8*lane +: 8];
        wire signed [7:0] value = in_vector[8*lane +: 8];
        wire signed [8:0] delta = {query[7], query} - {value[7], value};
        assign magnitude[lane] = delta[8] ? -delta[7:0] : delta[7:0];
    end endgenerate

    wire [8:0] pair0 = {1'b0, magnitude[0]} + {1'b0, magnitude[1]};
    wire [8:0] pair1 = {1'b0, magnitude[2]} + {1'b0, magnitude[3]};
    wire [8:0] pair2 = {1'b0, magnitude[4]} + {1'b0, magnitude[5]};
    wire [8:0] pair3 = {1'b0, magnitude[6]} + {1'b0, magnitude[7]};
    wire [9:0] half0 = {1'b0, pair0} + {1'b0, pair1};
    wire [9:0] half1 = {1'b0, pair2} + {1'b0, pair3};
    reg [10:0] stage_threshold;
    reg [15:0] stage_id;
    reg [9:0] stage_half0, stage_half1;
    reg stage_valid, pending;
    wire [10:0] distance = {1'b0, stage_half0} + {1'b0, stage_half1};
    wire advance = !pending || out_ready;

    assign out_valid = pending && !reset;
    assign in_ready = !reset && (!stage_valid || advance);

    always @(posedge clk) begin
        if (reset) begin
            stage_valid <= 1'b0;
            pending <= 1'b0;
        end else begin
            if (advance) begin
                pending <= stage_valid && distance <= stage_threshold;
                if (stage_valid) begin
                    out_id <= stage_id;
                    out_distance <= distance;
                end
            end
            if (in_ready) begin
                stage_valid <= in_valid;
                if (in_valid) begin
                    stage_id <= in_id;
                    stage_threshold <= in_threshold;
                    stage_half0 <= half0;
                    stage_half1 <= half1;
                end
            end
        end
    end
endmodule
