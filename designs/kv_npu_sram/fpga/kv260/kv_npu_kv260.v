module kv_npu_kv260 (
    input wire clk, reset,
    input wire [10:0] control,
    input wire [31:0] write_data,
    output reg [31:0] read_data,
    output reg [1:0] status
);
    localparam IDLE = 2'd0, REQUEST = 2'd1, RESPONSE = 2'd2;
    reg [1:0] state;
    reg [9:0] command;
    reg [31:0] request_data;
    wire bus_reset = reset || control[10];
    wire req_ready, rsp_valid, rsp_error;
    wire [31:0] rsp_data;

    kv_npu_sram npu (
        .clk(clk), .reset(bus_reset),
        .bus_req_valid(state == REQUEST), .bus_req_ready(req_ready),
        .bus_write(command[8]), .bus_addr(command[7:0]), .bus_wdata(request_data),
        .bus_rsp_valid(rsp_valid), .bus_rsp_ready(state == RESPONSE),
        .bus_rdata(rsp_data), .bus_error(rsp_error)
    );

    always @(posedge clk) begin
        if (bus_reset) begin
            state <= IDLE;
            status <= {1'b0, control[9]};
            read_data <= 0;
        end else begin
            case (state)
                IDLE: if (control[9] != status[0]) begin
                    command <= control[9:0];
                    request_data <= write_data;
                    state <= REQUEST;
                end
                REQUEST: if (req_ready)
                    state <= RESPONSE;
                RESPONSE: if (rsp_valid) begin
                    status <= {rsp_error, command[9]};
                    read_data <= rsp_data;
                    state <= IDLE;
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
