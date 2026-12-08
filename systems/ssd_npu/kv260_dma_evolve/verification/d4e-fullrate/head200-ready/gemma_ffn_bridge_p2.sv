`default_nettype none
// One token, channel-ordered pairs -> one native Q8_0 block per 32 pairs.
module gemma_ffn_bridge_p2 #(parameter ROM_FILE="gelu.hex", parameter COMPACT_ROM=0,
    parameter GROUPS_FILE="gelu_groups.hex", parameter SHAPES_FILE="gelu_shapes.hex") (
    input wire clk, resetn,
    input wire pair_valid, output wire pair_ready,
    input wire signed [63:0] gate_q40, up_q40,
    output wire block_valid, input wire block_ready, output wire [271:0] block_data,
    output reg fault
);
    `include "ffn_numeric.svh"
    gemma_ffn_fp32_bridge_p2 #(.ROM_FILE(ROM_FILE),.COMPACT_ROM(COMPACT_ROM),
        .GROUPS_FILE(GROUPS_FILE),.SHAPES_FILE(SHAPES_FILE)) datapath
        (.clk(clk),.resetn(resetn),.pair_valid(pair_valid),.pair_ready(pair_ready),
         .gate_f32(q40_fp(gate_q40)),.up_f32(q40_fp(up_q40)),
         .block_valid(block_valid),.block_ready(block_ready),.block_data(block_data),.fault(fault));
endmodule

// One token, channel-ordered pairs -> one native Q8_0 block per 32 pairs.
module gemma_ffn_fp32_bridge_p2 #(parameter ROM_FILE="gelu.hex", parameter COMPACT_ROM=0,
    parameter GROUPS_FILE="gelu_groups.hex", parameter SHAPES_FILE="gelu_shapes.hex") (
    input wire clk, resetn,
    input wire pair_valid, output wire pair_ready,
    input wire [31:0] gate_f32, up_f32,
    output wire block_valid, input wire block_ready, output wire [271:0] block_data,
    output reg fault
);
    `include "ffn_numeric.svh"
    localparam PAIR=0, LOOKUP=1, PRODUCT=2, STORE=3, SCALE=4, SCALE_WAIT=5,
               INVERSE=6, INVERSE_WAIT=7, CODE_READ=8, CODE_MUL=9, CODE_STORE=10, SEND=11, READ_SHAPE=12,
               PRODUCT2=13, CODE_MUL2=14;
    reg [3:0] state;
    reg [4:0] index;
    reg [31:0] gate,up,gelu,product,maximum,inv,code_float,scaled;
    reg [31:0] values[0:31];
    reg [15:0] scale_half;
    reg [255:0] codes;
    wire [15:0] lookup;
    wire [31:0] gate_float=gate_f32;
    wire [15:0] half_addr=fp_half(gate_float);
    generate if (COMPACT_ROM) begin : compact_memory
        ffn_gelu_compact #(.GROUPS_FILE(GROUPS_FILE),.SHAPES_FILE(SHAPES_FILE)) mem
            (.clk(clk),.enable(pair_valid && pair_ready),.address(half_addr),.value(lookup));
    end else begin : full_memory
        (* rom_style="block" *) reg [15:0] lut[0:65535];
        initial $readmemh(ROM_FILE,lut);
        reg [15:0] lookup_q;
        always @(posedge clk) if (pair_valid && pair_ready) lookup_q<=lut[half_addr];
        assign lookup=lookup_q;
    end endgenerate
    wire [31:0] div_out;
    wire div_done;
    ffn_div divide(.clk(clk),.resetn(resetn),.start(state==SCALE || state==INVERSE),
        .a(state==SCALE ? maximum : 32'h3f800000),
        .b(state==SCALE ? 32'h42fe0000 : inv),.result(div_out),.done(div_done));
    assign pair_ready=resetn && state==PAIR;
    assign block_valid=resetn && state==SEND;
    assign block_data={codes,scale_half};
    // The same floating multiplier serves the GEGLU and code-generation phases.
    // Stage 1: product, exponent sum, sign and zero flag, registered. Stage 2: normalize and round.
    wire [31:0] mul_a=state==CODE_MUL ? code_float : gelu;
    wire [31:0] mul_b=state==CODE_MUL ? inv : up;
    reg [47:0] m_p;
    reg signed [10:0] m_ex;
    reg m_sign,m_zero;
    always @(posedge clk) if (state==PRODUCT || state==CODE_MUL) begin
        m_p<={24'd0,1'b1,mul_a[22:0]}*{24'd0,1'b1,mul_b[22:0]};
        m_ex<=$signed({3'b000,mul_a[30:23]})+$signed({3'b000,mul_b[30:23]})-11'sd127;
        m_sign<=mul_a[31]^mul_b[31];
        m_zero<=mul_a[30:23]==8'd0 || mul_b[30:23]==8'd0;
    end
    function automatic [31:0] fp_mul_finish(input [47:0] p, input signed [10:0] ex0, input sign, input zero);
        reg signed [10:0] ex;
        reg [22:0] frac;
        reg [30:0] body;
        reg guard;
        reg sticky;
        reg up;
        begin
            ex = ex0;
            if (p[47]) begin
                ex = ex + 11'sd1;
                frac = p[46:24];
                guard = p[23];
                sticky = |p[22:0];
            end else begin
                frac = p[45:23];
                guard = p[22];
                sticky = |p[21:0];
            end
            up = guard & (sticky | frac[0]);
            body = {ex[7:0], frac} + {30'd0, up};
            if (zero || (ex < 11'sd0))
                fp_mul_finish = {sign, 31'd0};
            else if (ex >= 11'sd255)
                fp_mul_finish = {sign, 8'hff, 23'd0};
            else if (body[30:23] == 8'd0)
                fp_mul_finish = {sign, 31'd0};
            else
                fp_mul_finish = {sign, body};
        end
    endfunction
    wire [31:0] multiplied=fp_mul_finish(m_p,m_ex,m_sign,m_zero);
    always @(posedge clk) begin
        if (!resetn) begin
            state<=PAIR; index<=0; maximum<=0; fault<=0;
        end else case (state)
            PAIR: if (pair_valid) begin gate<=gate_float; up<=up_f32; state<=COMPACT_ROM ? READ_SHAPE : LOOKUP; end
            READ_SHAPE: state<=LOOKUP;
            LOOKUP: begin
                if (gate[30:0]>=31'h41200000) gelu<=gate[31] ? 32'd0 : gate;
                else gelu<=half_fp(lookup);
                state<=PRODUCT;
            end
            PRODUCT: state<=PRODUCT2;
            PRODUCT2: begin
                product<=gate[31] && gate[30:0]>=31'h41200000 ? 32'd0 : multiplied;
                state<=STORE;
            end
            STORE: begin
                values[index]<=product;
                if (product[30:0]>maximum[30:0]) maximum<={1'b0,product[30:0]};
                index<=index+1'b1;
                state<=index==31 ? SCALE : PAIR;
            end
            SCALE: state<=SCALE_WAIT;
            SCALE_WAIT: if (div_done) begin
                scale_half<=fp_half(div_out);
                if (div_out[30:0]>=31'h477ff000) fault<=1;
                inv<=div_out;
                if (div_out==0) begin codes<=0; state<=SEND; end
                else state<=INVERSE;
            end
            INVERSE: state<=INVERSE_WAIT;
            INVERSE_WAIT: if (div_done) begin inv<=div_out; state<=CODE_READ; end
            CODE_READ: begin code_float<=values[index]; state<=CODE_MUL; end
            CODE_MUL: state<=CODE_MUL2;
            CODE_MUL2: begin scaled<=multiplied; state<=CODE_STORE; end
            CODE_STORE: begin
                codes[index*8+:8]<=fp_code(scaled);
                index<=index+1'b1;
                state<=index==31 ? SEND : CODE_READ;
            end
            SEND: if (block_ready) begin maximum<=0; state<=PAIR; end
            default: begin fault<=1; state<=PAIR; end
        endcase
    end
endmodule
`default_nettype wire
