module publication_tb;
    reg clk=0;always #1 clk=~clk;
    reg resetn=0,begin_valid=0,token_valid=0,token_pair=0,token_gather=0;
    reg [15:0] begin_epoch=9,token_epoch=9,token_position=0;
    reg [31:0] token_id=2,token_second_id=818,pair_scratch=32'h20016000;
    wire begin_ready,token_ready,cmd_valid,retire_ready,cmd_shared,context_one,kv_commit,kv_commit_one;
    wire result_valid,first_published,pair_rewind;
    wire [1:0] result_status;wire [7:0] cmd_op;wire [15:0] cmd_position,cmd_epoch;
    wire [31:0] cmd_read_bytes,cmd_write_bytes;wire [9:0] cmd_index;
    reg pending=0,commit_done=0,inject_second=0,inject_copy=0;
    wire later_fault=inject_second && context_one && cmd_index==24;
    reg [31:0] count=0,published=0,replays=0;reg [15:0] expected_first=511;
    always @(posedge clk)begin
        pending<=cmd_valid;
        if(cmd_valid)count<=count+1;
        if(first_published)published<=published+1;
        if(pair_rewind)replays<=replays+1;
        if(kv_commit)commit_done<=!commit_done;else commit_done<=0;
    end
    gemma_decoder scheduler(.clk,.resetn,.line_probe_addr(32'b0),.line_contained(),.begin_valid,.begin_ready,.begin_epoch,
        .begin_bases({32'h40000000,32'h38000000,32'h30000000,32'h20000000,32'h10000000,32'h09000000,32'h01000000}),
        .token_valid,.token_ready,.token_epoch,.token_position,.token_id,.token_gather,.token_pair,.token_second_id,.pair_scratch,
        .pair_active(),.cmd_shared,.context_one,.kv_commit,.kv_commit_one,.pair_first_position(),.kv_base(),.cmd_second_src0(),.cmd_second_dst(),
        .pair_clear(),.pair_rewind,.first_published,.commit_done,.commit_fault(inject_copy && kv_commit_one),.second_retire_ok(1'b1),.second_only_failed(1'b0),
        .cmd_valid,.cmd_ready(1'b1),.cmd_epoch,.cmd_position,.cmd_index,.cmd_token_id(),.cmd_op,.cmd_layer(),.cmd_head(),
        .cmd_width(),.cmd_rows(),.cmd_src0(),.cmd_src1(),.cmd_src2(),.cmd_dst(),.cmd_read_bytes,.cmd_write_bytes,.cmd_first_key(),.cmd_visible_keys(),
        .retire_valid(pending),.retire_ready,.retire_quiescent(1'b1),.retire_fault(later_fault),.retire_epoch(cmd_epoch),.retire_position(cmd_position),
        .retire_index(cmd_index),.retire_read_bytes(cmd_read_bytes),.retire_write_bytes(cmd_write_bytes),.retire_token_id(32'd9),
        .result_valid,.result_ready(1'b1),.result_status,.result_is_begin(),.result_has_token(),.result_token_id(),.issued_commands(),.retired_commands(),.stale_completions());
    task session(input integer ep);
        begin begin_epoch=ep;token_epoch=ep;begin_valid=1;@(negedge clk);begin_valid=0;
        while(!result_valid)@(negedge clk);if(result_status!=0)$fatal(1,"begin");@(negedge clk);end
    endtask
    task request(input integer pos,input reg paired,input integer expected_status);
        begin token_position=pos;token_pair=paired;token_valid=1;@(negedge clk);token_valid=0;
        while(!result_valid)@(negedge clk);if(result_status!=expected_status)$fatal(1,"public status at position %d",pos);@(negedge clk);end
    endtask
    integer old_count;
    initial begin
        repeat(2)@(negedge clk);resetn=1;session(9);
        for(integer p=0;p<511;p++)request(p,0,0);
        inject_copy=1;request(511,1,2);
        if(published!=1 || replays!=0)$fatal(1,"partial copy replayed or acknowledged late position");
        old_count=count;request(512,0,1);if(count!=old_count)$fatal(1,"poisoned slot used");
        inject_copy=0;session(10);old_count=count;request(511,0,1);if(count!=old_count)$fatal(1,"stale prefix at new BEGIN");
        inject_second=1;request(0,1,2);if(published!=2 || replays!=1)$fatal(1,"precopy second failure did not replay first");
        old_count=count;request(1,0,1);if(count!=old_count)$fatal(1,"admitted same-session after failure");
        $display("PASS public 511/512 second copy error publishes only 511, blocks 512 and new-session stale prefix; pre-copy second-position failure replays first before poisoning second");$finish;
    end
endmodule
