// Included only in the bounded host/e2e test wrapper.
`ifdef GEMMA_DUAL_HEAD
    wire sys_run,head_run;
    gemma_dual_reset fence(.*);
`else
    wire sys_run=resetn;
`endif
    wire [7:0] op,layer;wire [9:0] pc;
    wire [15:0] epoch,position;wire [17:0] in_token;
    wire [31:0] width,rows,src0,src1,src2,dst;
    wire sv,sr,rv,rr;
    wire hr,hv,hf,mr,mv,mf;wire [9:0] hi,mi;wire [15:0] he,me,hp,mp;wire [17:0] ht;
    wire [31:0] hrd,hwr,mrd,mwr;
    wire is_head=op!=1;
    assign sr=is_head?hr:mr;
    assign rv=is_head?hv:mv;
    wire [31:0] reads=is_head?hrd:mrd,writes=is_head?hwr:mwr;
    wire [17:0] result_id=is_head?ht:0;
    gemma_decoder scheduler(.clk(clk),.resetn(sys_run),.line_probe_addr(0),.line_contained(),
        .begin_valid(host_begin),.begin_ready(),.begin_epoch(16'd51),
        .begin_bases({32'h70000000,32'h20000000,32'h50000000,32'h40000000,32'h30000000,32'h10000000,32'h01000000}),
        .token_valid(host_token),.token_ready(),.token_epoch(16'd51),.token_position(16'd0),.token_id(0),.token_gather(1'b1),
        .cmd_valid(sv),.cmd_ready(sr),.cmd_op(op),.cmd_index(pc),.cmd_epoch(epoch),.cmd_position(position),
        .cmd_layer(layer),.cmd_token_id(in_token),.cmd_head(),.cmd_width(width),.cmd_rows(rows),
        .cmd_src0(src0),.cmd_src1(src1),.cmd_src2(src2),.cmd_dst(dst),.cmd_read_bytes(),.cmd_write_bytes(),
        .cmd_first_key(),.cmd_visible_keys(),.retire_valid(rv),.retire_ready(rr),.retire_quiescent(1'b1),.retire_fault(is_head?hf:mf),
        .retire_epoch(is_head?he:me),.retire_position(is_head?hp:mp),.retire_index(is_head?hi:mi),
        .retire_read_bytes(reads),.retire_write_bytes(writes),.retire_token_id({14'd0,result_id}),
        .result_valid(host_result),.result_ready(host_result_ready),.result_is_begin(host_is_begin),.result_has_token(host_has_token),
        .result_status(host_status),.result_token_id(host_id),.issued_commands(host_issued),.retired_commands(host_retired),.stale_completions(host_stale));
    gemma_move_endpoint begin_endpoint(.clk(clk),.resetn(sys_run),.cmd_valid(sv && !is_head),.cmd_ready(mr),.cmd_op(op),
        .cmd_layer(layer),.cmd_index(pc),.cmd_epoch(epoch),.cmd_position(position),.cmd_token_id(in_token),
        .cmd_src0(src0),.cmd_src1(src1),.cmd_dst(dst),.retire_valid(mv),.retire_ready(rr && !is_head),.retire_fault(mf),
        .retire_index(mi),.retire_epoch(me),.retire_position(mp),.retire_read_bytes(mrd),.retire_write_bytes(mwr),
        .mem_valid(begin_mem_valid),.mem_ready(1'b0),.mem_write(),.mem_addr(),.mem_wdata(),.rsp_valid(1'b0),.rsp_ready(),
        .rsp_error(1'b0),.rsp_data(128'h0));
    assign observe_issue=sv && sr && is_head;
    assign observe_retire=rv && rr && is_head;
    assign observed_op=op;assign observed_input=src0;assign observed_output=dst;
    assign {retire_valid,retire_index,retire_epoch,retire_position,retire_token,retire_fault,retire_reads,retire_writes,cmd_ready}=
        {hv,hi,he,hp,ht,hf,hrd,hwr,hr};
    head_fabric dut(.cmd_valid(sv && is_head),.cmd_ready(hr),.cmd_op(op),.cmd_index(pc),.cmd_epoch(epoch),
        .cmd_position(position),.cmd_width(width),.cmd_rows(rows),.cmd_src0(src0),.cmd_src1(src1),.cmd_src2(src2),.cmd_dst(dst),
        .retire_valid(hv),.retire_ready(rr && is_head),.retire_token(ht),.retire_fault(hf),.retire_index(hi),
        .retire_epoch(he),.retire_position(hp),.retire_reads(hrd),.retire_writes(hwr),.*);
