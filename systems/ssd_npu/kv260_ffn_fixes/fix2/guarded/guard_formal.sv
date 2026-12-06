// Scalar independent per-command beat budget for the first three row lengths
// plus the zero-row case. Data has no control dependencies before completion.
module guard_formal(input clk, input s_valid);
    (* anyconst *) reg [1:0] nr;
    wire [31:0] rows={30'b0,nr};
    reg [1:0] phase=0;
    always @(posedge clk) if(phase!=2) phase<=phase+1;
    wire resetn=phase!=0;
    wire start=phase==1;
    wire s_ready, done;
    projections dut(.clk(clk),.resetn(resetn),.start(start),.rows(rows),.row_base(32'd0),
        .s_valid(s_valid),.s_ready(s_ready),.s_data(128'd0),.done(done));
    wire [8:0] expected=nr==0 ? 9'd43 : nr==1 ? 9'd86 : nr==2 ? 9'd128 : 9'd171;
    reg [8:0] accepted=0;
    always @(posedge clk) begin
        if(!resetn) accepted<=0;
        else if (phase==2 && s_valid && s_ready) accepted<=accepted+1;
        if(phase==2) begin
            assert(accepted<=expected);
            if(accepted==expected) assert(!s_ready);
            if(done) assert(accepted==expected);
        end
    end
endmodule
