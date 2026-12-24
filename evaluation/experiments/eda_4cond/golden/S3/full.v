module TopModule (
	clk,
	d,
	q
);
	input wire clk;
	input wire [7:0] d;
	output reg [7:0] q;
	initial q = 8'hxx;
	always @(posedge clk) q <= d;
endmodule