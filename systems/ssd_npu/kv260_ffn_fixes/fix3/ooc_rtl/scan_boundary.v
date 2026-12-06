`timescale 1ns / 1ps
`default_nettype none

// Standalone OOC scan boundary: launches every DUT input from a fabric FF and
// captures every DUT output in a fabric FF so only `clk` crosses the OOC top.
module scan_boundary #(
    parameter integer INPUT_BITS  = 2,
    parameter integer OUTPUT_BITS = 2
) (
    input  wire                   clk,
    input  wire                   serial_in,
    input  wire                   capture,
    output wire                   serial_out,
    output wire [INPUT_BITS-1:0]  in_bus,
    input  wire [OUTPUT_BITS-1:0] out_bus
);
    (* shreg_extract = "no", keep = "true" *) reg [INPUT_BITS-1:0]  launch;
    (* shreg_extract = "no", keep = "true" *) reg [OUTPUT_BITS-1:0] sample;
    (* shreg_extract = "no" *)                reg [OUTPUT_BITS-1:0] scan_out;

    always @(posedge clk) begin
        launch <= {launch[INPUT_BITS-2:0], serial_in};
        sample <= out_bus;
        if (capture)
            scan_out <= sample;
        else
            scan_out <= {1'b0, scan_out[OUTPUT_BITS-1:1]};
    end

    assign in_bus     = launch;
    assign serial_out = scan_out[0];
endmodule

`default_nettype wire
