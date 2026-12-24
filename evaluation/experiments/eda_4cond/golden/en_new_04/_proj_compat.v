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
	wire [9:0] u;
	assign u = insn;
	always @(posedge clk or posedge areset)
		if (areset)
			y <= 5'd0;
		else
			case (u[9-:2])
				2'd0: y <= u[7-:4] + u[3-:4];
				2'd1: y <= u[7-:4] - u[3-:4];
				2'd2: y <= u[7-:4] & u[3-:4];
				default: y <= u[7-:4] | u[3-:4];
			endcase
endmodule