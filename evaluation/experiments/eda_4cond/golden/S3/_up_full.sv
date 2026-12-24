module TopModule (
	clk,
	d,
	q
);
	input logic clk;
	input logic [7:0] d;
	output logic [7:0] q;
	initial q = 8'hxx;
	always_ff @(posedge clk) q <= d;
endmodule