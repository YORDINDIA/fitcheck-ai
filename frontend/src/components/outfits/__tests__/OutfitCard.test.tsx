import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { Outfit } from '@/types'
import { OutfitCard } from '../OutfitCard'

const outfit = {
  id: 'o1',
  name: 'Beach day',
  item_ids: ['a', 'b', 'c'],
  images: [],
  is_favorite: false,
  worn_count: 0,
} as unknown as Outfit

describe('OutfitCard grid tile', () => {
  it('states the piece count once on a tile with no look yet', () => {
    render(<OutfitCard outfit={outfit} />)
    expect(screen.getByText('Generate look')).toBeInTheDocument()
    expect(screen.getByText('3 items')).toBeInTheDocument()
    expect(screen.queryByText(/pieces?$/)).not.toBeInTheDocument()
  })

  it('keeps a 44px heart target around a smaller disc, without opening the look', () => {
    const onClick = vi.fn()
    const onToggleFavorite = vi.fn()
    render(<OutfitCard outfit={outfit} onClick={onClick} onToggleFavorite={onToggleFavorite} />)
    const heart = screen.getByRole('button', { name: 'Add to favorites' })
    expect(heart).toHaveClass('h-11', 'w-11')
    expect(heart.firstElementChild).toHaveClass('h-8', 'w-8')
    fireEvent.click(within(heart).getByText((_, node) => node?.tagName === 'SPAN'))
    expect(onToggleFavorite).toHaveBeenCalledTimes(1)
    expect(onClick).not.toHaveBeenCalled()
  })
})
