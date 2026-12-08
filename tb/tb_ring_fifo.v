`timescale 1ns/1ps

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

    ring_fifo_top dut (
        .clk(clk), .rst_n(rst_n), .depth_sel(depth_sel),
        .wr_en(wr_en), .wr_data(wr_data), .full(full), .almost_full(almost_full),
        .rd_en(rd_en), .rd_data(rd_data), .empty(empty), .almost_empty(almost_empty),
        .level(level)
    );

    integer cycle;
    integer fail;
    integer i;
    integer seen_level;
    task tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            $display("ROW %0d sel=%0d wr=%0d wd=%02h rd=%0d rdv=%02h full=%0d empty=%0d af=%0d ae=%0d lvl=%0d",
                cycle, depth_sel, wr_en, wr_data, rd_en, rd_data, full, empty, almost_full, almost_empty, level);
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

    initial begin
        cycle = 0;
        fail = 0;
        $display("BEGIN ringfifo tb");
        rst_n = 0;
        wr_en = 0; rd_en = 0; wr_data = 0; depth_sel = 0;
        repeat (3) tick;
        rst_n = 1;
        tick;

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

        if (fail == 0) $display("PASS all");
        else $display("FAIL count=%0d", fail);
        $display("END ringfifo tb");
        $finish;
    end
endmodule
