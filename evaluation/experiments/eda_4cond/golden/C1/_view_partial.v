module TopModule (
	clk,
	rst,
	a,
	b,
	cin,
	q,
	sum,
	cout
);
	input clk;
	input rst;
	input a;
	input b;
	input cin;
	output wire [3:0] q;
	output wire sum;
	output wire cout;
endmodule