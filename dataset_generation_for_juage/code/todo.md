

========== creating todo ============= 

> generate toxonomy.json first for each batch 
    - domain 
    - topic 
    - number of samples 
    - length ration of samples 
        - small
        - medium 
        - large 
    - deficulty 
    - ..etc 

> generate batch samples for each batch 
    - vllm.generate(
        toxonomy.json 
        spac.md 
        systemPrompt.md 
        ..etc 
    )

> validation batch samples 
    failed_samples , pass_samples = validation_func(
        batch_output
    )
    # failed samples included what is the region they fail it help to pass them. 
    vllm.generate(
        toxonomy.json, 
        spac.md, 
        repire_failed_samples_systemPrompt.md, 
        ..etc
    )
    return all_pass_samples


> save in common file 
    save_in_file(pass_samples)


