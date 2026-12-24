module TopModule (
	clk,
	d,
	q
);
	input logic clk;
	input logic d;
	output logic q;
	initial q = 1'hx;
	always_ff @(posedge clk) q <= d;
endmodule