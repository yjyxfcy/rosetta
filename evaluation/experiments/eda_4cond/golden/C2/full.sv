interface fsm_if(input logic clk);
    logic in;
    logic areset;
    logic out;
    modport dut(input clk, input in, input areset, output out);
endinterface

module TopModule (fsm_if.dut f);
    typedef enum logic [1:0] { A = 0, B = 1, C = 2, D = 3 } state_t;
    state_t state, next;

    always_comb begin
        case (state)
            A: next = f.in ? B : A;
            B: next = f.in ? B : C;
            C: next = f.in ? D : A;
            D: next = f.in ? B : C;
        endcase
    end

    always_ff @(posedge f.clk or posedge f.areset) begin
        if (f.areset) state <= A;
        else state <= next;
    end

    assign f.out = (state == D);
endmodule
