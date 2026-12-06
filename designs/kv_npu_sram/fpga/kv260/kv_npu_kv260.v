module kv_npu_kv260 (
    input wire clk, reset,
    input wire [10:0] control,
    input wire [31:0] write_data,
    output reg [31:0] read_data,
    output reg [1:0] status
);
    localparam IDLE = 2'd0, REQUEST = 2'd1, RESPONSE = 2'd2, DOT_COMMIT = 2'd3;
    reg [1:0] state;
    reg [9:0] command;
    reg [31:0] request_data;
    wire bus_reset = reset || control[10];
    wire req_ready, rsp_valid, rsp_error;
    wire [31:0] rsp_data;

    wire dot_address = (command[7:0] >= 8'h24 && command[7:0] <= 8'h3c &&
                        command[1:0] == 0) || command[7:0] == 8'h44;
    reg dot_active, have_x, dot_valid;
    reg [2:0] word_index;
    reg [31:0] x_word, block_count;
    reg signed [31:0] sums [0:3];
    wire signed [15:0] product [0:3];
    reg signed [15:0] product_q [0:3];
    genvar lane;
    generate
        for (lane = 0; lane < 4; lane = lane + 1) begin : multipliers
            assign product[lane] = $signed(x_word[lane*8 +: 8]) *
                                   $signed(request_data[lane*8 +: 8]);
        end
    endgenerate
    integer j;

    kv_npu_sram npu (
        .clk(clk), .reset(bus_reset),
        .bus_req_valid(state == REQUEST && !dot_address), .bus_req_ready(req_ready),
        .bus_write(command[8]), .bus_addr(command[7:0]), .bus_wdata(request_data),
        .bus_rsp_valid(rsp_valid), .bus_rsp_ready(state == RESPONSE),
        .bus_rdata(rsp_data), .bus_error(rsp_error)
    );

    always @(posedge clk) begin
        if (bus_reset) begin
            state <= IDLE;
            status <= {1'b0, control[9]};
            read_data <= 0;
            dot_active <= 0;
            dot_valid <= 0;
            have_x <= 0;
            word_index <= 0;
            block_count <= 0;
            for (j = 0; j < 4; j = j + 1) sums[j] <= 0;
        end else begin
            case (state)
                IDLE: if (control[9] != status[0]) begin
                    command <= control[9:0];
                    request_data <= write_data;
                    state <= REQUEST;
                end
                REQUEST: if (dot_address) begin
                    state <= IDLE;
                    status <= {1'b0, command[9]};
                    read_data <= 0;
                    case (command[7:0])
                        8'h24: if (!command[8]) read_data <= 32'h51384431;
                               else if (request_data == 0) begin
                                   dot_active <= 1;
                                   have_x <= 0;
                                   dot_valid <= 0;
                                   word_index <= 0;
                                   for (j = 0; j < 4; j = j + 1) sums[j] <= 0;
                               end else status[1] <= 1;
                        8'h28: if (command[8] && dot_active && !have_x) begin
                                   x_word <= request_data;
                                   have_x <= 1;
                               end else status[1] <= 1;
                        8'h2c: if (command[8] && dot_active && have_x) begin
                                   for (j = 0; j < 4; j = j + 1)
                                       product_q[j] <= product[j];
                                   // Delay acknowledgement until accumulation finishes.
                                   status <= status;
                                   read_data <= read_data;
                                   state <= DOT_COMMIT;
                               end else status[1] <= 1;
                        8'h30, 8'h34, 8'h38, 8'h3c:
                               if (!command[8] && dot_valid) read_data <= sums[command[3:2]];
                               else status[1] <= 1;
                        8'h44: if (!command[8]) read_data <= block_count;
                               else status[1] <= 1;
                        default: status[1] <= 1;
                    endcase
                end else if (req_ready)
                    state <= RESPONSE;
                RESPONSE: if (rsp_valid) begin
                    status <= {rsp_error, command[9]};
                    read_data <= rsp_data;
                    state <= IDLE;
                end
                DOT_COMMIT: begin
                    if (word_index[0]) begin
                        sums[2] <= sums[2] + product_q[0] + product_q[1];
                        sums[3] <= sums[3] + product_q[2] + product_q[3];
                    end else begin
                        sums[0] <= sums[0] + product_q[0] + product_q[1];
                        sums[1] <= sums[1] + product_q[2] + product_q[3];
                    end
                    have_x <= 0;
                    read_data <= 0;
                    word_index <= word_index + 1'b1;
                    if (word_index == 7) begin
                        block_count <= block_count + 1'b1;
                        dot_active <= 0;
                        dot_valid <= 1;
                    end
                    status <= {1'b0, command[9]};
                    state <= IDLE;
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
