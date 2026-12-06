module slice_tb;
  reg clk=0, resetn=0, start=0, s_valid=0;
  always #5 clk=~clk;
  reg [127:0] s_data=0, words[0:6815];
  wire s_ready, busy, done;
  wire [3:0] top_valid;
  wire [127:0] top_index;
  wire [255:0] top_value;
  wire [1:0] flags;
  wire [31:0] rows_done, beats_in;
  wire [63:0] checksum;
  kv_q8_head_tile dut(.clk(clk), .resetn(resetn), .start(start), .rows(32'd4),
    .row_base(32'd0), .s_valid(s_valid), .s_ready(s_ready), .s_data(s_data),
    .busy(busy), .done(done), .top_valid(top_valid), .top_index(top_index),
    .top_value(top_value), .flags(flags), .rows_done(rows_done), .beats_in(beats_in),
    .checksum(checksum));
  integer call_index, sent, k;
  initial begin
    $readmemh("weights.hex",words);
    repeat(3) @(negedge clk);
    resetn=1;
    for(call_index=0;call_index<32;call_index=call_index+1) begin
      @(negedge clk); start=1;
      @(negedge clk); start=0; sent=0;
      while(sent<213) begin
        s_valid=1; s_data=words[call_index*213+sent];
        @(posedge clk);
        if(s_ready) sent=sent+1;
        @(negedge clk);
      end
      s_valid=0;
      while(!done) @(negedge clk);
      if(rows_done!==4 || flags!==0 || beats_in!==213 || top_valid!==15)
        $fatal(1,"incomplete/flagged slice");
      for(k=0;k<4;k=k+1) $display("score %0d %0d %0d %0d",call_index,k,
        top_index[k*32+:32],$signed(top_value[k*64+:64]));
    end
    $finish;
  end
  initial begin #200000; $fatal(1,"timeout"); end
endmodule
