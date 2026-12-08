// 同步环形 FIFO：写口入队 / 读口出队 / 满空与水位
// 底座故意在「几乎满」判定上留可改空间，方便出题
module ring_fifo #(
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
    output wire [$clog2(DEPTH+1)-1:0] level
);
    localparam PTR_W = $clog2(DEPTH);

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [PTR_W:0] wr_ptr;
    reg [PTR_W:0] rd_ptr;

    wire [PTR_W:0] wr_ptr_next = wr_ptr + {{PTR_W{1'b0}}, 1'b1};
    wire [PTR_W:0] rd_ptr_next = rd_ptr + {{PTR_W{1'b0}}, 1'b1};

    // 同拍既写又读时水位不变；满态同拍读出后写口仍可入队；空态禁止空读
    wire do_rd = rd_en && !empty;
    wire do_wr = wr_en && (!full || do_rd);

    assign level = wr_ptr - rd_ptr;
    assign empty = (level == 0);
    assign full  = (level == DEPTH);
    // 底座：almost_full 用「>= ALMOST_FULL」——题面可要求改成严格 > 或跟满绑一轴
    assign almost_full  = (level >= ALMOST_FULL);
    assign almost_empty = (level <= ALMOST_EMPTY);

    integer i;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= 0;
            rd_ptr <= 0;
            rd_data <= 0;
            for (i = 0; i < DEPTH; i = i + 1)
                mem[i] <= 0;
        end else begin
            if (do_wr) begin
                mem[wr_ptr[PTR_W-1:0]] <= wr_data;
                wr_ptr <= wr_ptr_next;
            end
            if (do_rd) begin
                rd_data <= mem[rd_ptr[PTR_W-1:0]];
                rd_ptr <= rd_ptr_next;
            end
        end
    end
endmodule
