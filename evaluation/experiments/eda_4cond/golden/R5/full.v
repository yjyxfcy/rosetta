module TopModule (
	clk,
	d,
	q
);
	input wire clk;
	input wire d;
	output reg q;
	initial q = 1'hx;
	always @(posedge clk) q <= d;
endmodule