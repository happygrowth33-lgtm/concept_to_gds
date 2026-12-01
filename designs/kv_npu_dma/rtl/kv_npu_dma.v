module kv_npu_dma (
    input wire clk, reset,
    input wire cmd_valid,
    output wire cmd_ready,
    input wire [31:0] cmd_base,
    input wire [2:0] cmd_pages,
    input wire [15:0] cmd_query,
    input wire [7:0] cmd_tag,
    input wire [3:0] cmd_epoch,
    output wire mem_req_valid,
    input wire mem_req_ready,
    output wire [31:0] mem_req_addr,
    input wire mem_rsp_valid,
    output wire mem_rsp_ready,
    input wire [31:0] mem_rsp_data,
    input wire mem_rsp_error,
    output wire cpl_valid,
    input wire cpl_ready,
    output reg cpl_error,
    output reg [7:0] cpl_tag,
    output reg [3:0] cpl_epoch,
    output wire [19:0] cpl_denominator,
    output wire [111:0] cpl_sums
);
    localparam IDLE = 3'd0, MEM_REQ = 3'd1, MEM_RSP = 3'd2, NPU_REQ = 3'd3,
               NPU_RSP = 3'd4, CLEAR_NPU = 3'd5, COMPLETE = 3'd6;
    localparam LOAD = 4'd0, QUERY = 4'd1, CONFIG = 4'd2, START = 4'd3,
               POLL = 4'd4, DENOM = 4'd5, SUM0 = 4'd6, SUM1 = 4'd7,
               SUM2 = 4'd8, SUM3 = 4'd9, IDENTITY = 4'd10, ACK = 4'd11;
    reg [2:0] state;
    reg [3:0] operation;
    reg [31:0] base, staged_word;
    reg [5:0] words, word_index;
    reg [2:0] pages;
    reg [15:0] query;
    reg [19:0] denominator;
    reg [111:0] sums;

    wire [5:0] cmd_words = {cmd_pages, 3'b000} - {3'b000, cmd_pages};
    wire [32:0] last_address = {1'b0, cmd_base} + {25'b0, cmd_words, 2'b00} - 33'd4;
    wire invalid_descriptor = cmd_pages == 0 || cmd_pages > 4 ||
                              cmd_base[1:0] != 0 || last_address[32];
    assign cmd_ready = !reset && state == IDLE;
    assign mem_req_valid = !reset && state == MEM_REQ;
    assign mem_req_addr = base + {24'b0, word_index, 2'b00};
    assign mem_rsp_ready = !reset && state == MEM_RSP;
    assign cpl_valid = !reset && state == COMPLETE;
    assign cpl_denominator = cpl_error ? 20'b0 : denominator;
    assign cpl_sums = cpl_error ? 112'b0 : sums;

    reg npu_write;
    reg [7:0] npu_address;
    reg [31:0] npu_wdata;
    wire npu_ready, npu_valid, npu_error;
    wire [31:0] npu_rdata;
    kv_npu_sram npu (
        .clk(clk), .reset(reset || state == CLEAR_NPU),
        .bus_req_valid(!reset && state == NPU_REQ), .bus_req_ready(npu_ready),
        .bus_write(npu_write), .bus_addr(npu_address), .bus_wdata(npu_wdata),
        .bus_rsp_valid(npu_valid), .bus_rsp_ready(!reset && state == NPU_RSP),
        .bus_rdata(npu_rdata), .bus_error(npu_error)
    );

    always @* begin
        npu_address = 8'h00;
        npu_wdata = 0;
        npu_write = 0;
        case (operation)
            LOAD: begin
                npu_address = 8'h80 + {word_index, 2'b00};
                npu_wdata = staged_word;
                npu_write = 1;
            end
            QUERY: begin npu_address = 8'h04; npu_wdata = {16'b0, query}; npu_write = 1; end
            CONFIG: begin
                npu_address = 8'h08;
                npu_wdata = {17'b0, cpl_epoch, cpl_tag, pages};
                npu_write = 1;
            end
            START: begin npu_wdata = 1; npu_write = 1; end
            DENOM: npu_address = 8'h0c;
            SUM0: npu_address = 8'h10;
            SUM1: npu_address = 8'h14;
            SUM2: npu_address = 8'h18;
            SUM3: npu_address = 8'h1c;
            IDENTITY: npu_address = 8'h20;
            ACK: begin npu_wdata = 2; npu_write = 1; end
            default: begin end
        endcase
    end

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            operation <= LOAD;
            base <= 0;
            staged_word <= 0;
            words <= 0;
            word_index <= 0;
            pages <= 0;
            query <= 0;
            cpl_error <= 0;
            cpl_tag <= 0;
            cpl_epoch <= 0;
            denominator <= 0;
            sums <= 0;
        end else begin
            case (state)
                IDLE: if (cmd_valid) begin
                    base <= cmd_base;
                    words <= cmd_words;
                    word_index <= 0;
                    pages <= cmd_pages;
                    query <= cmd_query;
                    cpl_tag <= cmd_tag;
                    cpl_epoch <= cmd_epoch;
                    cpl_error <= invalid_descriptor;
                    operation <= LOAD;
                    state <= invalid_descriptor ? COMPLETE : MEM_REQ;
                end
                MEM_REQ: if (mem_req_ready)
                    state <= MEM_RSP;
                MEM_RSP: if (mem_rsp_valid) begin
                    if (!mem_rsp_error) begin
                        staged_word <= mem_rsp_data;
                        state <= NPU_REQ;
                    end else begin
                        cpl_error <= 1;
                        state <= COMPLETE;
                    end
                end
                NPU_REQ: if (npu_ready)
                    state <= NPU_RSP;
                NPU_RSP: if (npu_valid) begin
                    if (!npu_error && (operation != IDENTITY || npu_rdata == {20'b0, cpl_epoch, cpl_tag})) begin
                        state <= NPU_REQ;
                        case (operation)
                            LOAD: begin
                                if (word_index + 6'd1 == words)
                                    operation <= QUERY;
                                else begin
                                    word_index <= word_index + 6'd1;
                                    state <= MEM_REQ;
                                end
                            end
                            POLL: if (npu_rdata[1]) operation <= DENOM;
                            DENOM: begin denominator <= npu_rdata[19:0]; operation <= SUM0; end
                            SUM0: begin sums[27:0] <= npu_rdata[27:0]; operation <= SUM1; end
                            SUM1: begin sums[55:28] <= npu_rdata[27:0]; operation <= SUM2; end
                            SUM2: begin sums[83:56] <= npu_rdata[27:0]; operation <= SUM3; end
                            SUM3: begin sums[111:84] <= npu_rdata[27:0]; operation <= IDENTITY; end
                            ACK: state <= COMPLETE;
                            default: operation <= operation + 4'd1;
                        endcase
                    end else begin
                        cpl_error <= 1;
                        state <= CLEAR_NPU;
                    end
                end
                CLEAR_NPU: state <= COMPLETE;
                COMPLETE: if (cpl_ready) state <= IDLE;
                default: state <= IDLE;
            endcase
        end
    end
endmodule
