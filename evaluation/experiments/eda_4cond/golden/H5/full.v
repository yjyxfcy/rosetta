module TopModule (
	in,
	sel,
	out
);
	reg _sv2v_0;
	input wire [7:0] in;
	input wire [2:0] sel;
	output reg [7:0] out;
	always @(*) begin
		if (_sv2v_0)
			;
		out = (in >> sel) | (in << (8 - sel));
	end
	initial _sv2v_0 = 0;
endmodule