// 负例对照封装（禁止用于交付）：端口与 ring_fifo_top 完全一致，
// 内部三档全部实例化回绕缺陷模块，供同一测试台同一激励跑红态对照。
module ring_fifo_top_wrapbug (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] depth_sel, // 0:8  1:16  2:32
    input  wire       wr_en,
    input  wire [7:0] wr_data,
    output wire       full,
    output wire       almost_full,
    input  wire       rd_en,
    output wire [7:0] rd_data,
    output wire       empty,
    output wire       almost_empty,
    output wire [5:0] level
);
    wire full8, af8, empty8, ae8;
    wire full16, af16, empty16, ae16;
    wire full32, af32, empty32, ae32;
    wire [3:0] lvl8;
    wire [4:0] lvl16;
    wire [5:0] lvl32;
    wire [7:0] rd8, rd16, rd32;

    ring_fifo_wrapbug #(.DEPTH(8),  .WIDTH(8), .ALMOST_FULL(6),  .ALMOST_EMPTY(2)) u8 (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en && depth_sel==2'd0), .wr_data(wr_data),
        .full(full8), .almost_full(af8),
        .rd_en(rd_en && depth_sel==2'd0), .rd_data(rd8),
        .empty(empty8), .almost_empty(ae8), .level(lvl8)
    );
    ring_fifo_wrapbug #(.DEPTH(16), .WIDTH(8), .ALMOST_FULL(12), .ALMOST_EMPTY(3)) u16 (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en && depth_sel==2'd1), .wr_data(wr_data),
        .full(full16), .almost_full(af16),
        .rd_en(rd_en && depth_sel==2'd1), .rd_data(rd16),
        .empty(empty16), .almost_empty(ae16), .level(lvl16)
    );
    ring_fifo_wrapbug #(.DEPTH(32), .WIDTH(8), .ALMOST_FULL(24), .ALMOST_EMPTY(4)) u32 (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en && depth_sel==2'd2), .wr_data(wr_data),
        .full(full32), .almost_full(af32),
        .rd_en(rd_en && depth_sel==2'd2), .rd_data(rd32),
        .empty(empty32), .almost_empty(ae32), .level(lvl32)
    );

    assign full = (depth_sel==2'd0) ? full8 : (depth_sel==2'd1) ? full16 : full32;
    assign almost_full = (depth_sel==2'd0) ? af8 : (depth_sel==2'd1) ? af16 : af32;
    assign empty = (depth_sel==2'd0) ? empty8 : (depth_sel==2'd1) ? empty16 : empty32;
    assign almost_empty = (depth_sel==2'd0) ? ae8 : (depth_sel==2'd1) ? ae16 : ae32;
    assign rd_data = (depth_sel==2'd0) ? rd8 : (depth_sel==2'd1) ? rd16 : rd32;
    assign level = (depth_sel==2'd0) ? {2'b0, lvl8} : (depth_sel==2'd1) ? {1'b0, lvl16} : lvl32;
endmodule
