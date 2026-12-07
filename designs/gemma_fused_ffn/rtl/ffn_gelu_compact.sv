`default_nettype none
// Two synchronous immutable ROM reads. fp16 address 0x4900 is exactly 10.
// The caller implements the original binary32 gate thresholds separately.
module ffn_gelu_compact #(
    parameter GROUPS_FILE="gelu_groups.hex",
    parameter SHAPES_FILE="gelu_shapes.hex"
) (
    input wire clk, enable,
    input wire [15:0] address,
    output wire [15:0] value
);
    wire [11:0] magnitude=address[14:3];
    wire [12:0] group_index=address[15] ? {1'b0,magnitude}+13'd2337 : {1'b0,magnitude};
    (* rom_style="block" *) reg [24:0] groups[0:4673];
    (* rom_style="block" *) reg [71:0] shapes[0:511];
    initial begin
        $readmemh(GROUPS_FILE,groups);
        $readmemh(SHAPES_FILE,shapes);
    end
    reg [24:0] group_q;
    reg [71:0] shape_q;
    reg [2:0] lane_q, selected;
    reg [15:0] base;
    always @(posedge clk) begin
        if(enable) begin
            group_q<=groups[address[14:0]<=15'h4900 ? group_index : 13'd0];
            lane_q<=address[2:0];
        end
        shape_q<=shapes[group_q[24:16]];
        base<=group_q[15:0];
        selected<=lane_q;
    end
    wire [8:0] delta=shape_q[selected*9+:9];
    assign value=base+{{7{delta[8]}},delta};
endmodule
`default_nettype wire
