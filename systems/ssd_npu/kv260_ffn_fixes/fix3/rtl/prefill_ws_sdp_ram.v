`timescale 1ns / 1ps
`default_nettype none

// Simple dual-port synchronous SRAM (1 write port, 1 registered read port)
// without reset on rdata so Vivado and Yosys infer UltraScale+ BRAM/LUTRAM cleanly.
module prefill_ws_sdp_ram #(
    parameter integer ADDR_W = 6,
    parameter integer DATA_W = 274
) (
    input  wire              clk,
    input  wire              we,
    input  wire [ADDR_W-1:0] waddr,
    input  wire [DATA_W-1:0] wdata,
    input  wire [ADDR_W-1:0] raddr,
    output reg  [DATA_W-1:0] rdata
);
    localparam integer DEPTH = (1 << ADDR_W);
    reg [DATA_W-1:0] mem [0:DEPTH-1];

    always @(posedge clk) begin
        if (we)
            mem[waddr] <= wdata;
        rdata <= mem[raddr];
    end
endmodule

`default_nettype wire
