// FFN-FIX1 activation store: 20 blocks of {18-bit decoded scale, 32 bytes}.
// Distributed RAM, one write port and one asynchronous read port. The caller
// registers write data, address and enable in a stage of their own, drives
// the read address from a flip-flop and registers the read data.
module ffn_act_store (
    input  wire         clk,
    input  wire         write,
    input  wire [4:0]   write_index,
    input  wire [273:0] write_data,
    input  wire [4:0]   read_index,
    output wire [273:0] read_data
);
    (* ram_style = "distributed" *) reg [273:0] mem [0:31];
    always @(posedge clk)
        if (write)
            mem[write_index] <= write_data;
    assign read_data = mem[read_index];
endmodule
