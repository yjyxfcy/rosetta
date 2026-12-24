module TopModule (
	clk,
	reset,
	q
);
	input logic clk;
	input logic reset;
	output logic [3:0] q;
	always_ff @(posedge clk)
		if (reset || (q == 10))
			q <= 1;
		else
			q <= q + 1;
endmodule