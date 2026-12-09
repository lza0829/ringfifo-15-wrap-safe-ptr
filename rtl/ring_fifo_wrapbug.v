// 负例对照模块（禁止用于交付）：
// 朴素环形 FIFO 实现，故意保留两类典型回绕缺陷——
//   1) 读写指针只取 $clog2(DEPTH) 位，自然回绕后同槽歧义，满态写入覆盖未读数据；
//   2) 水位为裸增减计数器，不做满写/空读抑制，满后继续写水位越过深度（非法大数），
//      空后继续读水位下溢，按无符号呈现为大数（即“变负”）。
// 仅用于制造「回绕炸数红态」导出，与 ring_fifo.v 的回绕安全绿态形成对照。
module ring_fifo_wrapbug #(
    parameter DEPTH = 8,
    parameter WIDTH = 8,
    parameter ALMOST_FULL = 6,
    parameter ALMOST_EMPTY = 2
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             wr_en,
    input  wire [WIDTH-1:0] wr_data,
    output wire             full,
    output wire             almost_full,
    input  wire             rd_en,
    output reg  [WIDTH-1:0] rd_data,
    output wire             empty,
    output wire             almost_empty,
    output reg  [$clog2(DEPTH+1)-1:0] level
);
    localparam PTR_W = $clog2(DEPTH);

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    // 缺陷一：指针少一位，回绕后无 MSB 保护
    reg [PTR_W-1:0] wr_ptr;
    reg [PTR_W-1:0] rd_ptr;

    // 缺陷二：使能不看满空，满写/空读一律作用于水位
    wire do_wr = wr_en;
    wire do_rd = rd_en;

    assign full         = (level == DEPTH);
    assign empty        = (level == 0);
    assign almost_full  = (level >= ALMOST_FULL);
    assign almost_empty = (level <= ALMOST_EMPTY);

    integer i;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= 0;
            rd_ptr <= 0;
            level  <= 0;
            rd_data <= 0;
            for (i = 0; i < DEPTH; i = i + 1)
                mem[i] <= 0;
        end else begin
            if (do_wr) begin
                mem[wr_ptr] <= wr_data;
                wr_ptr <= wr_ptr + 1'b1;
            end
            if (do_rd) begin
                rd_data <= mem[rd_ptr];
                rd_ptr <= rd_ptr + 1'b1;
            end
            // 裸计数：无满空抑制，越界后即炸
            if (do_wr && do_rd)
                level <= level;
            else if (do_wr)
                level <= level + 1'b1;
            else if (do_rd)
                level <= level - 1'b1;
        end
    end
endmodule
