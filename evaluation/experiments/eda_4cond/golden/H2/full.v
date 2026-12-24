module TopModule (
	clk,
	reset,
	q
);
	reg _sv2v_0;
	input wire clk;
	input wire reset;
	output reg [7:0] q;
	reg [7:0] bin;
	always @(posedge clk)
		if (reset)
			bin <= 8'd0;
		else
			bin <= bin + 8'd1;
	always @(*) begin
		if (_sv2v_0)
			;
		q = bin ^ (bin >> 1);
	end
	initial _sv2v_0 = 0;
endmodule