module TopModule (
	in,
	state,
	next_state,
	out
);
	input in;
	input [1:0] state;
	output wire [1:0] next_state;
	output wire out;
endmodule