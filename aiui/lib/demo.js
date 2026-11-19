const followUps = [
    ['What’s a good place to start?', 'Start with a short walk by the water and leave time for coffee.'],
    ['What should I bring?', 'Bring a light layer and comfortable shoes.'],
    ['Can you keep this flexible?', 'Yes. Leave the afternoon open so you can stay longer wherever you like.'],
];

export function demoTurn(number) {
    if (number === 0) {
        return [
            'Can you put together a relaxed Saturday in Vancouver?',
            'I’d keep it relaxed, with a waterfront walk and time for a long lunch.',
        ];
    }
    return followUps[(number - 1) % followUps.length];
}

const tasks = [
    {
        label: 'Vancouver itinerary',
        output: 'Start at English Bay, walk part of the seawall, then stop for lunch in the West End.',
    },
    {
        label: 'Saturday follow-up',
        output: 'Keep a light layer handy and leave the afternoon open for coffee or a longer walk.',
    },
];

export function demoTask(completedTurns) {
    return tasks[((completedTurns - 1) / 2) % tasks.length];
}

export function mockVoiceLevel(elapsed) {
    const syllables = [0.12, 0.64, 0.95, 0.42, 0.76, 0.09, 0.24, 0.87, 0.55, 0.18, 0.72, 0.40];
    const sample = elapsed / 117;
    const index = Math.floor(sample);
    const fraction = sample - index;
    const start = syllables[index % syllables.length];
    const end = syllables[(index + 1) % syllables.length];
    return start + (end - start) * (fraction * fraction * (3 - 2 * fraction));
}
