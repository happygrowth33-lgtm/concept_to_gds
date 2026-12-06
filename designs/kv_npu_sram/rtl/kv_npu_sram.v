module kv_npu_sram (
    input wire clk, reset,
    input wire bus_req_valid,
    output wire bus_req_ready,
    input wire bus_write,
    input wire [7:0] bus_addr,
    input wire [31:0] bus_wdata,
    output wire bus_rsp_valid,
    input wire bus_rsp_ready,
    output reg [31:0] bus_rdata,
    output reg bus_error
);
    localparam IDLE = 3'd0, START = 3'd1, FETCH = 3'd2, COLLECT = 3'd3,
               SEND = 3'd4, WAIT_RESULT = 3'd5;
    reg [2:0] state;
    wire busy = state != IDLE;
    reg done, response_valid, read_pending;
    reg [31:0] initialized;
    reg [15:0] query;
    reg [14:0] config_word;

    reg [4:0] page_base;
    reg [2:0] word_index;
    reg [1:0] page_number;
    reg [3:0] mask;
    reg [63:0] keys;
    reg [127:0] values;

    wire query_ready, page_ready, result_valid;
    wire [7:0] result_tag;
    wire [3:0] result_epoch;
    wire [19:0] denominator;
    wire [111:0] numerators;
    reg [11:0] completed_id;
    reg [19:0] completed_denominator;
    reg [111:0] completed_numerators;
    kv_attention attention (
        .clk(clk), .reset(reset),
        .req_valid(state == START), .req_ready(query_ready),
        .req_tag(config_word[10:3]), .req_epoch(config_word[14:11]),
        .req_pages(config_word[2:0]), .req_query(query),
        .page_valid(state == SEND), .page_ready(page_ready),
        .page_tag(config_word[10:3]), .page_epoch(config_word[14:11]),
        .page_mask(mask), .page_index(page_number), .page_keys(keys), .page_values(values),
        .out_valid(result_valid), .out_ready(state == WAIT_RESULT),
        .out_tag(result_tag), .out_epoch(result_epoch),
        .out_denominator(denominator), .out_numerators(numerators)
    );

    assign bus_req_ready = !reset && !response_valid && !read_pending;
    assign bus_rsp_valid = !reset && response_valid;
    wire accept = bus_req_valid && bus_req_ready;
    wire [4:0] host_word = bus_addr[6:2];
    wire host_access = accept && bus_addr[7] && bus_addr[1:0] == 0 && !busy;
    // Issue the next word while the previous registered read is collected.
    wire next_word = state == COLLECT && word_index != 6;
    wire sram_fetch = !reset && (state == FETCH || next_word);
    wire [4:0] fetch_address = page_base + {2'b00, word_index} + {4'b0, next_word};
    wire sram_enable = sram_fetch || (host_access && (bus_write || initialized[host_word]));
    wire [31:0] read_data;
    kv_page_sram sram (
        .clk(clk), .enable(sram_enable), .write_enable(host_access && bus_write),
        .address(sram_fetch ? fetch_address : host_word),
        .write_data(bus_wdata), .read_data(read_data)
    );

    wire [2:0] page_count = config_word[2:0];
    wire pages_loaded = (page_count == 1 && (&initialized[6:0])) ||
                        (page_count == 2 && (&initialized[13:0])) ||
                        (page_count == 3 && (&initialized[20:0])) ||
                        (page_count == 4 && (&initialized[27:0]));
    wire [27:0] selected_sum = completed_numerators[28*(bus_addr[3:2]) +: 28];

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            initialized <= 0;
            config_word <= 0;
            query <= 0;
            done <= 0;
            response_valid <= 0;
            read_pending <= 0;
            bus_rdata <= 0;
            bus_error <= 0;
        end else begin
            if (response_valid && bus_rsp_ready)
                response_valid <= 0;
            if (read_pending) begin
                bus_rdata <= read_data;
                response_valid <= 1;
                read_pending <= 0;
            end

            case (state)
                START: if (query_ready) state <= FETCH;
                FETCH: state <= COLLECT;
                COLLECT: begin
                    case (word_index)
                        0: mask <= read_data[3:0];
                        1: keys[31:0] <= read_data;
                        2: keys[63:32] <= read_data;
                        3: values[31:0] <= read_data;
                        4: values[63:32] <= read_data;
                        5: values[95:64] <= read_data;
                        6: values[127:96] <= read_data;
                        default: begin end
                    endcase
                    if (word_index == 6)
                        state <= SEND;
                    else begin
                        word_index <= word_index + 3'd1;
                    end
                end
                SEND: if (page_ready) begin
                    if ({1'b0, page_number} + 3'd1 == page_count)
                        state <= WAIT_RESULT;
                    else begin
                        page_number <= page_number + 2'd1;
                        page_base <= page_base + 5'd7;
                        word_index <= 0;
                        state <= FETCH;
                    end
                end
                WAIT_RESULT: if (result_valid) begin
                    completed_id <= {result_epoch, result_tag};
                    completed_denominator <= denominator;
                    completed_numerators <= numerators;
                    done <= 1;
                    state <= IDLE;
                end
                default: begin end
            endcase

            if (accept) begin
                response_valid <= 1;
                bus_rdata <= 0;
                bus_error <= 0;
                if (bus_addr[1:0] != 0) begin
                    bus_error <= 1;
                end else if (bus_addr[7]) begin
                    if (busy || (!bus_write && !initialized[host_word]))
                        bus_error <= 1;
                    else if (bus_write)
                        initialized[host_word] <= 1;
                    else begin
                        read_pending <= 1;
                        response_valid <= 0;
                    end
                end else if (bus_write) begin
                    case (bus_addr)
                        8'h00: begin
                            if (bus_wdata == 1 && !busy && !done && pages_loaded) begin
                                word_index <= 0;
                                page_number <= 0;
                                page_base <= 0;
                                state <= START;
                            end else if (bus_wdata == 2 && done)
                                done <= 0;
                            else
                                bus_error <= 1;
                        end
                        8'h04: if (busy) bus_error <= 1; else query <= bus_wdata[15:0];
                        8'h08: if (busy) bus_error <= 1; else config_word <= bus_wdata[14:0];
                        default: bus_error <= 1;
                    endcase
                end else begin
                    case (bus_addr)
                        8'h00: bus_rdata <= {30'b0, done, busy};
                        8'h04: bus_rdata <= {16'b0, query};
                        8'h08: bus_rdata <= {17'b0, config_word};
                        8'h0c: if (done) bus_rdata <= {12'b0, completed_denominator}; else bus_error <= 1;
                        8'h10, 8'h14, 8'h18, 8'h1c:
                            if (done) bus_rdata <= {{4{selected_sum[27]}}, selected_sum}; else bus_error <= 1;
                        8'h20: if (done) bus_rdata <= {20'b0, completed_id}; else bus_error <= 1;
                        default: bus_error <= 1;
                    endcase
                end
            end
        end
    end
endmodule
