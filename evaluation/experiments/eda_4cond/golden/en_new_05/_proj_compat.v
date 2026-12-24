module TopModule (
	clk,
	insn,
	areset,
	y
);
	input clk;
	input [9:0] insn;
	input areset;
	output reg [4:0] y;
	wire [4:0] a;
	wire [4:0] b;
	assign a = {1'b0, insn[7:4]};
	assign b = {1'b0, insn[3:0]};
	localparam signed [31:0] cfg_pkg_W = 5;
	localparam [4:0] cfg_pkg_BIAS = 5'd3;
	always @(posedge clk or posedge areset)
		if (areset)
			y <= 5'd0;
		else
			case (insn[9:8])
				2'd0: y <= (a + b) + cfg_pkg_BIAS;
				2'd1: y <= a - b;
				2'd2: y <= a & b;
				default: y <= a | b;
			endcase
endmodule