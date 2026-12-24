module TopModule (
	in,
	out,
	valid
);
	reg _sv2v_0;
	input wire [7:0] in;
	output reg [2:0] out;
	output reg valid;
	integer i;
	always @(*) begin
		if (_sv2v_0)
			;
		out = 3'd0;
		valid = 1'b0;
		for (i = 0; i < 8; i = i + 1)
			if (in[i]) begin
				out = i[2:0];
				valid = 1'b1;
			end
	end
	initial _sv2v_0 = 0;
endmodule