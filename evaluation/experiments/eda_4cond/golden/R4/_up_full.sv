module TopModule (
	a,
	b,
	cin,
	cout,
	sum
);
	input logic a;
	input logic b;
	input logic cin;
	output logic cout;
	output logic sum;
	assign {cout, sum} = (a + b) + cin;
endmodule