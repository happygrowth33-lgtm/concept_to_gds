`default_nettype none
// One write and one synchronous read port. Register the complete beat before
// serializing; BRAM arbitration never withdraws an already-visible scalar.
module gemma_attention_fifo #(parameter ADDR_BITS=6)(
    input wire clk, clear, grant, push, input wire [127:0] push_data,
    output wire space, output wire scalar_valid, input wire scalar_ready,
    output wire [31:0] scalar_data
);
    (* ram_style="block" *) reg [127:0] memory[0:(1<<ADDR_BITS)-1];
    reg [ADDR_BITS-1:0] wp,rp;
    reg [ADDR_BITS:0] fill;
    reg [127:0] current;
    reg current_valid;
    reg [1:0] lane;
    wire consume=scalar_valid && scalar_ready;
    wire read_beat=!clear && grant && fill!=0 && (!current_valid || (consume && lane==3));
    assign scalar_valid=!clear && current_valid;
    assign scalar_data=current[lane*32+:32];
    assign space=fill!=(1<<ADDR_BITS);
    always @(posedge clk) begin
        if(push && !clear) memory[wp]<=push_data;
        if(read_beat) current<=memory[rp];
        if(clear) begin wp<=0; rp<=0; fill<=0; lane<=0; current_valid<=0; end
        else begin
            if(push) wp<=wp+1'b1;
            if(read_beat) rp<=rp+1'b1;
            case({push,read_beat})
                2'b10:fill<=fill+1'b1;
                2'b01:fill<=fill-1'b1;
                default: ;
            endcase
            if(consume) begin
                lane<=lane+1'b1;
                if(lane==3) current_valid<=0;
            end
            if(read_beat) begin current_valid<=1; lane<=0; end
        end
    end
`ifdef FORMAL
    reg past_valid=0;
    initial assume(clear);
    always @(posedge clk) begin
        past_valid<=1;
        if(push && !clear) assume(space);
        if(past_valid) begin
            assert(fill<=(1<<ADDR_BITS));
            assert(wp-rp==fill[ADDR_BITS-1:0]);
            if($past(clear)) begin assert(fill==0); assert(!current_valid); end
            if(!$past(clear) && !clear && $past(scalar_valid && !scalar_ready)) begin
                assert(scalar_valid); assert($stable(scalar_data)); assert($stable(lane));
            end
            if(!$past(clear) && !$past(grant)) assert($stable(rp));
            if(!$past(clear) && $past(read_beat)) begin
                assert(current_valid); assert(lane==0); assert(current==$past(memory[rp]));
            end
        end
    end
`endif
endmodule
`default_nettype wire
