module kv_page_sram (
    input wire clk,
    input wire enable, write_enable,
    input wire [4:0] address,
    input wire [31:0] write_data,
    output reg [31:0] read_data
);
    reg [31:0] memory [0:31];

    always @(posedge clk) begin
        if (enable) begin
            if (write_enable)
                memory[address] <= write_data;
            else
                read_data <= memory[address];
        end
    end
endmodule
