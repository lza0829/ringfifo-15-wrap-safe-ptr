`timescale 1ns/1ps
// 环队长波测试台：
// 1) 保留浅/中/深三档短序列演阵（空读/满写/同拍读写/复位等证据）；
// 2) 每档追加总拍数明显高于深度的多圈写出长波，强制读写指针多次自然回绕；
// 3) 内置软件参考队列逐拍对拍：水位区间 [0,深度]、满空/几乎满空、出队数据先进先出；
// 4) 显式记录 WRAP（指针回绕）/ILLEGAL（水位炸数）/ORDER（乱序）/SWITCH（切档串档）标记；
// 5) 回绕段内禁止复位清零，只在切档入口做合法复位；末态排空到零。
module tb_ring_fifo;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] depth_sel = 0;
    reg wr_en = 0;
    reg [7:0] wr_data = 0;
    reg rd_en = 0;
    wire full, almost_full, empty, almost_empty;
    wire [7:0] rd_data;
    wire [5:0] level;

    always #5 clk = ~clk;

`ifdef WRAPBUG_DUT
    // 红态对照：同一激励驱动回绕缺陷实现（仅负例演阵使用）
    ring_fifo_top_wrapbug dut (
`else
    // 绿态交付：回绕安全的额外位指针实现
    ring_fifo_top dut (
`endif
        .clk(clk), .rst_n(rst_n), .depth_sel(depth_sel),
        .wr_en(wr_en), .wr_data(wr_data), .full(full), .almost_full(almost_full),
        .rd_en(rd_en), .rd_data(rd_data), .empty(empty), .almost_empty(almost_empty),
        .level(level)
    );

    integer cycle;
    integer fail;
    integer i;
    integer seen_level;
    integer long_rounds;
    integer total_rows;
    integer token;
    integer illegal_n;
    integer order_n;
    reg [15:0] lfsr;

    // 软件参考模型：三档各一份独立队列（邻档状态互不串扰）
    integer DEPTHS [0:2];
    integer AFTH   [0:2];
    integer AETH   [0:2];
    integer m_head [0:2];
    integer m_tail [0:2];
    integer m_len  [0:2];
    integer wrap_wr [0:2];
    integer wrap_rd [0:2];
    reg [7:0] mem0 [0:63];
    reg [7:0] mem1 [0:63];
    reg [7:0] mem2 [0:63];

    task model_reset;
        integer d;
        begin
            for (d = 0; d < 3; d = d + 1) begin
                m_head[d] = 0; m_tail[d] = 0; m_len[d] = 0;
                wrap_wr[d] = 0; wrap_rd[d] = 0;
            end
        end
    endtask

    task model_mem_put;
        input integer d;
        input integer idx;
        input [7:0] dat;
        begin
            if (d == 0) mem0[idx] = dat;
            else if (d == 1) mem1[idx] = dat;
            else mem2[idx] = dat;
        end
    endtask

    function [7:0] model_mem_get;
        input integer d;
        input integer idx;
        begin
            if (d == 0) model_mem_get = mem0[idx];
            else if (d == 1) model_mem_get = mem1[idx];
            else model_mem_get = mem2[idx];
        end
    endfunction

    // 一拍：先推进参考模型，再与 DUT 对拍
    task tick;
        integer d;
        integer do_w;
        integer do_r;
        reg [7:0] pop_exp;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            total_rows = total_rows + 1;
            d = depth_sel;
            if (!rst_n) begin
                model_reset;
            end else begin
                do_r = rd_en && (m_len[d] != 0);
                do_w = wr_en && ((m_len[d] != DEPTHS[d]) || do_r);
                // 先弹出再写入：满态同拍读写时两指针同槽，RTL 非阻塞赋值令 rd_data
                // 采边沿前旧值，参考模型必须先取队头，避免被同拍写入覆盖而误报乱序。
                if (do_r) begin
                    pop_exp = model_mem_get(d, m_head[d]);
                    m_head[d] = m_head[d] + 1;
                    if (m_head[d] == DEPTHS[d]) begin
                        m_head[d] = 0;
                        wrap_rd[d] = wrap_rd[d] + 1;
                        $display("WRAP cycle=%0d sel=%0d kind=RD count=%0d lvl=%0d", cycle, d, wrap_rd[d], m_len[d] - 1);
                    end
                    m_len[d] = m_len[d] - 1;
                end
                if (do_w) begin
                    model_mem_put(d, m_tail[d], wr_data);
                    m_tail[d] = m_tail[d] + 1;
                    if (m_tail[d] == DEPTHS[d]) begin
                        m_tail[d] = 0;
                        wrap_wr[d] = wrap_wr[d] + 1;
                        $display("WRAP cycle=%0d sel=%0d kind=WR count=%0d lvl=%0d", cycle, d, wrap_wr[d], m_len[d] + 1);
                    end
                    m_len[d] = m_len[d] + 1;
                end
            end

            $display("ROW %0d sel=%0d wr=%0d wd=%02h rd=%0d rdv=%02h full=%0d empty=%0d af=%0d ae=%0d lvl=%0d",
                cycle, depth_sel, wr_en, wr_data, rd_en, rd_data, full, empty, almost_full, almost_empty, level);

            if (rst_n) begin
                // 水位必须落在零到当前深度之间
                if (level < 0 || level > DEPTHS[d]) begin
                    illegal_n = illegal_n + 1;
                    fail = fail + 1;
                    $display("ILLEGAL sel=%0d lvl=%0d depth=%0d cycle=%0d", d, level, DEPTHS[d], cycle);
                end
                // 水位与参考模型一致
                if (level !== m_len[d]) begin
                    fail = fail + 1;
                    $display("FAIL level got=%0d exp=%0d @%0d", level, m_len[d], cycle);
                end
                // 满空自洽
                if (empty !== (m_len[d] == 0)) begin
                    fail = fail + 1;
                    $display("FAIL empty got=%0d exp=%0d @%0d", empty, (m_len[d] == 0), cycle);
                end
                if (full !== (m_len[d] == DEPTHS[d])) begin
                    fail = fail + 1;
                    $display("FAIL full got=%0d exp=%0d @%0d", full, (m_len[d] == DEPTHS[d]), cycle);
                end
                if (almost_full !== (m_len[d] >= AFTH[d])) begin
                    fail = fail + 1;
                    $display("FAIL almost_full got=%0d exp=%0d @%0d", almost_full, (m_len[d] >= AFTH[d]), cycle);
                end
                if (almost_empty !== (m_len[d] <= AETH[d])) begin
                    fail = fail + 1;
                    $display("FAIL almost_empty got=%0d exp=%0d @%0d", almost_empty, (m_len[d] <= AETH[d]), cycle);
                end
                // 成功出队一拍后 rd_data 须等于参考队头（回绕后仍先进先出）
                if (do_r) begin
                    if (rd_data !== pop_exp) begin
                        order_n = order_n + 1;
                        fail = fail + 1;
                        $display("ORDER sel=%0d got=%02h exp=%02h cycle=%0d", d, rd_data, pop_exp, cycle);
                    end
                end
            end
        end
    endtask

    task expect_level(input integer exp);
        begin
            if (level !== exp) begin
                $display("FAIL level got=%0d exp=%0d @%0d", level, exp, cycle);
                fail = fail + 1;
            end
        end
    endtask

    task lfsr_step;
        begin
            if (lfsr[0]) lfsr = (lfsr >> 1) ^ 16'hB400;
            else lfsr = lfsr >> 1;
        end
    endtask

    // 单档多圈回绕长波：填满（含满写抑制）→ 同拍读写 → 全出（含空读抑制）→ 随机长波 → 排空
    task long_wrap_block(input integer d);
        integer r;
        integer hold_level;
        begin
            // 切档入口合法复位；回绕段内部不再复位
            rst_n = 0; tick; rst_n = 1; tick;
            depth_sel = d[1:0];
            for (r = 0; r < long_rounds; r = r + 1) begin
                // 大进：填满后再多写三拍，满写抑制不得抬水位
                for (i = 0; i < DEPTHS[d] + 3; i = i + 1) begin
                    wr_en = 1; wr_data = token[7:0]; token = token + 1; tick;
                end
                wr_en = 0; tick;
                // 显式满写抑制一拍
                wr_en = 1; wr_data = 8'hFE; tick; wr_en = 0; tick;
                if (!full) begin
                    fail = fail + 1; $display("FAIL full marker sel=%0d round=%0d", d, r);
                end
                // 满态同拍读写：读腾位后写入，水位保持满
                for (i = 0; i < 4; i = i + 1) begin
                    wr_en = 1; wr_data = token[7:0]; token = token + 1; rd_en = 1; tick;
                end
                wr_en = 0; rd_en = 0; tick;
                if (level !== DEPTHS[d]) begin
                    fail = fail + 1; $display("FAIL concurrent level sel=%0d round=%0d lvl=%0d", d, r, level);
                end
                // 大出：全出后再多读三拍，空读抑制不得下水
                for (i = 0; i < DEPTHS[d] + 3; i = i + 1) begin
                    rd_en = 1; tick;
                end
                rd_en = 0; tick;
                // 显式空读抑制一拍
                rd_en = 1; tick; rd_en = 0; tick;
                if (!empty || level !== 0) begin
                    fail = fail + 1; $display("FAIL empty drain sel=%0d round=%0d", d, r);
                end
            end

            // 随机长波：拍数取深度六倍以上，读写任意穿插，指针在其中继续回绕
            lfsr = 16'hACE1 ^ (16'h10 * (d + 1));
            for (i = 0; i < DEPTHS[d] * 6; i = i + 1) begin
                lfsr_step;
                wr_en = lfsr[0];
                rd_en = lfsr[1];
                wr_data = token[7:0];
                token = token + 1;
                tick;
            end
            wr_en = 0; rd_en = 0; tick;

            // 邻档禁串：留半档水位，切走再切回，水位与满空必须原样
            for (i = 0; i < DEPTHS[d] / 2; i = i + 1) begin
                wr_en = 1; wr_data = token[7:0]; token = token + 1; tick;
            end
            wr_en = 0; tick;
            hold_level = level;
            begin : switch_away
                integer other;
                other = (d + 1) % 3;
                $display("SWITCH cycle=%0d from=%0d to=%0d hold=%0d", cycle, d, other, hold_level);
                depth_sel = other[1:0]; tick; tick;
                $display("SWITCH cycle=%0d from=%0d to=%0d hold=%0d", cycle, other, d, hold_level);
                depth_sel = d[1:0]; tick;
            end
            if (level !== hold_level) begin
                fail = fail + 1;
                $display("FAIL switch bleed sel=%0d got=%0d exp=%0d", d, level, hold_level);
            end

            // 排空本档，末态水位合法为零
            while (!empty) begin
                rd_en = 1; tick;
            end
            rd_en = 0; tick;
            expect_level(0);

            $display("WRAPSTAT sel=%0d wr_wrap=%0d rd_wrap=%0d rows=%0d",
                d, wrap_wr[d], wrap_rd[d], total_rows);
            if (wrap_wr[d] == 0 || wrap_rd[d] == 0) begin
                fail = fail + 1;
                $display("FAIL no pointer wrap sel=%0d wr=%0d rd=%0d", d, wrap_wr[d], wrap_rd[d]);
            end
        end
    endtask

    initial begin
        cycle = 0;
        fail = 0;
        total_rows = 0;
        token = 1;
        illegal_n = 0;
        order_n = 0;
        DEPTHS[0] = 8;  DEPTHS[1] = 16; DEPTHS[2] = 32;
        AFTH[0] = 6;    AFTH[1] = 12;   AFTH[2] = 24;
        AETH[0] = 2;    AETH[1] = 3;    AETH[2] = 4;
        model_reset;
        if (!$value$plusargs("ROUNDS=%d", long_rounds)) long_rounds = 4;
        $display("BEGIN ringfifo tb rounds=%0d", long_rounds);
        rst_n = 0;
        wr_en = 0; rd_en = 0; wr_data = 0; depth_sel = 0;
        repeat (3) tick;
        rst_n = 1;
        tick;

        // ===== 短序列演阵（保留原证据，供演阵表 A01-A12 核对）=====
        // 演阵：空读不得下水
        rd_en = 1; tick; rd_en = 0; expect_level(0);
        if (!empty) begin $display("FAIL empty"); fail = fail + 1; end

        // 入队 5 笔
        for (i = 0; i < 5; i = i + 1) begin
            wr_en = 1; wr_data = 8'h10 + i; tick;
        end
        wr_en = 0; tick; expect_level(5);

        // 出队 2 笔（读数据晚一拍，只核水位）
        for (i = 0; i < 2; i = i + 1) begin
            rd_en = 1; tick;
        end
        rd_en = 0; tick; expect_level(3);

        // 填到满（深度 8，当前 3，再写 5）
        for (i = 0; i < 5; i = i + 1) begin
            wr_en = 1; wr_data = 8'hA0 + i; tick;
        end
        wr_en = 0; tick; expect_level(8);
        if (!full) begin $display("FAIL full"); fail = fail + 1; end
        if (!almost_full) begin $display("FAIL almost_full"); fail = fail + 1; end

        // 满写不得涨水位
        seen_level = level;
        wr_en = 1; wr_data = 8'hFF; tick; wr_en = 0; tick;
        if (level !== seen_level) begin $display("FAIL full-write"); fail = fail + 1; end

        // 同拍读写（满态）：读出腾位后写口可入，水位仍满
        wr_en = 1; wr_data = 8'h55; rd_en = 1; tick;
        wr_en = 0; rd_en = 0; tick;
        expect_level(8);
        if (!full) begin $display("FAIL full after concurrent"); fail = fail + 1; end

        // 复位清零
        rst_n = 0; tick; rst_n = 1; tick; expect_level(0);

        // 深度 16 简测
        depth_sel = 2'd1;
        for (i = 0; i < 10; i = i + 1) begin
            wr_en = 1; wr_data = i[7:0]; tick;
        end
        wr_en = 0; tick; expect_level(10);
        // 水位十时几乎空应灭
        if (almost_empty) begin $display("FAIL almost_empty should be low"); fail = fail + 1; end

        // 交错：写 4 读 4，水位回落仍为十
        for (i = 0; i < 4; i = i + 1) begin
            wr_en = 1; wr_data = 8'h30 + i; tick; wr_en = 0; tick;
            rd_en = 1; tick; rd_en = 0; tick;
        end
        expect_level(10);

        // 出到几乎空线附近（水位 3）
        for (i = 0; i < 7; i = i + 1) begin
            rd_en = 1; tick;
        end
        rd_en = 0; tick; expect_level(3);
        if (!almost_empty) begin $display("FAIL almost_empty"); fail = fail + 1; end

        // 深度 32：连续 20 写入队
        rst_n = 0; tick; rst_n = 1; tick;
        depth_sel = 2'd2;
        for (i = 0; i < 20; i = i + 1) begin
            wr_en = 1; wr_data = 8'h40 + i; tick;
        end
        wr_en = 0; tick; expect_level(20);

        // 出 8 笔
        for (i = 0; i < 8; i = i + 1) begin
            rd_en = 1; tick;
        end
        rd_en = 0; tick; expect_level(12);

        // ===== 多圈回绕长波：浅环、中环、深环逐档过 =====
        long_wrap_block(0);
        long_wrap_block(1);
        long_wrap_block(2);

        // 深环收尾须排空，末态水位合法为零
        depth_sel = 2'd2;
        while (!empty) begin
            rd_en = 1; tick;
        end
        rd_en = 0; tick;
        expect_level(0);

        $display("SUMMARY rows=%0d illegal=%0d order_fail=%0d", total_rows, illegal_n, order_n);
        if (fail == 0) $display("PASS all");
        else $display("FAIL count=%0d", fail);
        $display("END ringfifo tb");
        $finish;
    end
endmodule
