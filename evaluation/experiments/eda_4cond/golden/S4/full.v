module TopModule (
	clk,
	reset,
	q
);
	input wire clk;
	input wire reset;
	output reg [3:0] q;
	always @(posedge clk)
		if (reset || (q == 4'd9))
			q <= 4'd0;
		else
			q <= q + 4'd1;
endmodule