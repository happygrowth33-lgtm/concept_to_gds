// Standalone timing harness. Each operator input is launched by a fabric FF;
// its outputs are captured by fabric FFs. Serial shifting exposes every bit
// while keeping the OOC partition crossing to four one-bit connections.
module scan_boundary #(parameter INPUT_BITS=2, OUTPUT_BITS=2)(
    input wire clk, serial_in, capture,
    output wire serial_out,
    output wire [INPUT_BITS-1:0] in_bus,
    input wire [OUTPUT_BITS-1:0] out_bus
);
    (* shreg_extract = "no", keep = "true" *) reg [INPUT_BITS-1:0] launch;
    (* shreg_extract = "no", keep = "true" *) reg [OUTPUT_BITS-1:0] sample;
    (* shreg_extract = "no" *) reg [OUTPUT_BITS-1:0] scan_out;
    always @(posedge clk) begin
        launch <= {launch[INPUT_BITS-2:0], serial_in};
        sample <= out_bus;
        if (capture)
            scan_out <= sample;
        else
            scan_out <= {1'b0,scan_out[OUTPUT_BITS-1:1]};
    end
    assign in_bus = launch;
    assign serial_out = scan_out[0];
endmodule
