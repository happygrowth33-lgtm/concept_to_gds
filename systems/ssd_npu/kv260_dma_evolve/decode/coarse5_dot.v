module coarse5_dot(
    input wire clk, resetn, valid_in, ready_out,
    output wire ready_in, valid_out,
    input wire [159:0] weight_high5,
    input wire [255:0] activation,
    // 7 * sum(min(a,0)) and 7 * sum(max(a,0)), calculated once per activation block.
    input wire signed [15:0] negative_tail, positive_tail,
    output wire signed [31:0] lower_dot, upper_dot
);
    wire [255:0] lower_weights;
    for(genvar i=0;i<32;i=i+1) begin : unpack
        assign lower_weights[8*i +: 8]={weight_high5[5*i +: 5],3'b000};
    end
    wire [127:0] partials;
    kv_q8_block core(.clk(clk),.resetn(resetn),.in_valid(valid_in),.in_ready(ready_in),
        .weights(lower_weights),.activations(activation),.out_valid(valid_out),
        .out_ready(ready_out),.partials(partials));
    reg signed [15:0] low[0:2], high[0:2];
    always @(posedge clk) if (ready_in) begin
        low[0]<=negative_tail;
        high[0]<=positive_tail;
        for(int j=1;j<3;j=j+1) begin
            low[j]<=low[j-1];
            high[j]<=high[j-1];
        end
    end
    wire signed [31:0] base_dot=($signed(partials[31:0])+$signed(partials[63:32]))+
                                 ($signed(partials[95:64])+$signed(partials[127:96]));
    assign lower_dot=base_dot+low[2];
    assign upper_dot=base_dot+high[2];
endmodule
