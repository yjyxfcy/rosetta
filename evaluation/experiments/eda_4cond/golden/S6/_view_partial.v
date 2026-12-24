module TopModule (
	clk,
	load,
	data,
	q
);
	input clk;
	input load;
	input [511:0] data;
	output wire [511:0] q;
endmodule