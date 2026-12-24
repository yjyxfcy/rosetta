module TopModule (
	clk,
	rst,
	wr_en,
	rd_en,
	din,
	dout,
	full,
	empty
);
	reg _sv2v_0;
	input wire clk;
	input wire rst;
	input wire wr_en;
	input wire rd_en;
	input wire [7:0] din;
	output reg [7:0] dout;
	output reg full;
	output reg empty;
	reg [7:0] mem [0:7];
	reg [2:0] wr_ptr;
	reg [2:0] rd_ptr;
	reg [3:0] count;
	always @(posedge clk)
		if (rst) begin
			wr_ptr <= 3'd0;
			rd_ptr <= 3'd0;
			count <= 4'd0;
			dout <= 8'd0;
		end
		else
			case ({wr_en && !full, rd_en && !empty})
				2'b10: begin
					mem[wr_ptr] <= din;
					wr_ptr <= wr_ptr + 3'd1;
					count <= count + 4'd1;
				end
				2'b01: begin
					dout <= mem[rd_ptr];
					rd_ptr <= rd_ptr + 3'd1;
					count <= count - 4'd1;
				end
				2'b11: begin
					mem[wr_ptr] <= din;
					wr_ptr <= wr_ptr + 3'd1;
					dout <= mem[rd_ptr];
					rd_ptr <= rd_ptr + 3'd1;
				end
				default:
					;
			endcase
	always @(*) begin
		if (_sv2v_0)
			;
		full = count == 4'd8;
		empty = count == 4'd0;
	end
	initial _sv2v_0 = 0;
endmodule