module TopModule (
	a,
	b,
	out
);
	input logic a;
	input logic b;
	output logic out;
	assign out = a & b;
endmodule