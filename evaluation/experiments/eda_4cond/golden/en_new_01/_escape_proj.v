module TopModule (
	clk,
	in,
	areset,
	out
);
	reg _sv2v_0;
	input clk;
	input in;
	input areset;
	output wire out;
	parameter IDLE = 0;
	parameter GOT1 = 1;
	parameter GOT11 = 2;
	parameter GOT110 = 3;
	reg [1:0] state;
	reg [1:0] next;
	always @(*) begin
		if (_sv2v_0)
			;
		case (state)
			IDLE: next = (in ? GOT1 : IDLE);
			GOT1: next = (in ? GOT11 : IDLE);
			GOT11: next = (in ? GOT11 : GOT110);
			GOT110: next = (in ? GOT1 : IDLE);
		endcase
	end
	always @(posedge clk or posedge areset)
		if (areset)
			state <= IDLE;
		else
			state <= next;
	assign out = state == GOT110;
	initial _sv2v_0 = 0;
endmodule