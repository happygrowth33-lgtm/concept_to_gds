// Physical characterization only. All datapath crossings have on-chip clocked endpoints.
// Checksum recirculation keeps result capture and stimulus observable in the netlist.
module projection4_timing(input wire clk);
    wire serial_out;
    (* shreg_extract = "no", dont_touch = "yes" *) reg [31:0] prbs = 32'hf00d1234;
    always @(posedge clk)
        prbs <= {prbs[30:0],prbs[31]^prbs[21]^prbs[1]^prbs[0]^serial_out};
    wire serial_in = prbs[8];
    wire capture = prbs[4];
    localparam L=4;
    wire resetn,start,busy,done;
    wire [L*32-1:0] rows,base,index,rows_done,beats;
    wire [L-1:0] valid,ready,result_valid;
    wire [L*128-1:0] data;
    wire [L*64-1:0] value;
    wire [L*2-1:0] flags;
    scan_boundary #(.INPUT_BITS(2+L*(32+32+1+128)), .OUTPUT_BITS(2+L*(1+1+32+64+2+32+32))) boundary(
        .clk(clk), .serial_in(serial_in), .capture(capture), .serial_out(serial_out),
        .in_bus({resetn,start,rows,base,valid,data}),
        .out_bus({ready,result_valid,index,value,flags,rows_done,beats,busy,done}));
    (* keep_hierarchy = "yes" *) projections_parallel #(.LANES(L)) dut(
        .clk(clk), .resetn(resetn), .start(start), .lane_rows(rows), .lane_base(base),
        .s_valid(valid), .s_ready(ready), .s_data(data), .m_valid(result_valid), .m_index(index),
        .m_value(value), .flags(flags), .rows_done(rows_done), .beats_in(beats), .busy(busy), .done(done));
endmodule
