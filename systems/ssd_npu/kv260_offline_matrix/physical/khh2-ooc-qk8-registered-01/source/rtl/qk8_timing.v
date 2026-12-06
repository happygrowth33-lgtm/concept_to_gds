module qk8_timing(input wire clk, serial_in, capture, output wire serial_out);
    localparam H=4, P=8;
    wire rst,q_valid,q_last,q_ready,k_valid,k_last,k_ready,s_valid,s_ready,err_frame;
    wire [H*P*16-1:0] q_data;
    wire [P*16-1:0] k_data;
    wire [H*32-1:0] s_data;
    wire [H-1:0] s_nonfinite;
    scan_boundary #(.INPUT_BITS(6+H*P*16+P*16), .OUTPUT_BITS(4+H*32+H)) boundary(
        .clk(clk), .serial_in(serial_in), .capture(capture), .serial_out(serial_out),
        .in_bus({rst,q_valid,q_last,q_data,k_valid,k_last,k_data,s_ready}),
        .out_bus({q_ready,k_ready,s_valid,s_data,s_nonfinite,err_frame}));
    (* keep_hierarchy = "yes" *) qk_score_unit #(.D(256), .H(H), .P(P), .OUT_DEPTH(2), .SCALE_SHIFT(0)) dut(
        .clk(clk), .rst(rst), .q_valid(q_valid), .q_ready(q_ready), .q_last(q_last), .q_data(q_data),
        .k_valid(k_valid), .k_ready(k_ready), .k_last(k_last), .k_data(k_data),
        .s_valid(s_valid), .s_ready(s_ready), .s_data(s_data), .s_nonfinite(s_nonfinite), .err_frame(err_frame));
endmodule
